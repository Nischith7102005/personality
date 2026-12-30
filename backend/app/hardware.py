"""Hardware detection + a real resource manager.

The manager is not decorative: it gates concurrent heavy jobs with a semaphore,
tracks the models that are actually resident (Ollama reports its own loaded
models via /api/ps) and enforces a VRAM budget by unloading the least recently
used model through the provider's own unload API before starting new work.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

import psutil

from . import config

try:  # optional; only used to read CUDA info when present
    import torch  # type: ignore

    _HAS_TORCH = True
except Exception:  # pragma: no cover - torch is not required
    _HAS_TORCH = False


def _run(cmd: list[str], timeout: float = 4.0) -> str:
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


@dataclass
class GpuInfo:
    vendor: str
    name: str
    vram_mb: int
    driver: str = ""
    source: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "vendor": self.vendor,
            "name": self.name,
            "vramMb": self.vram_mb,
            "driver": self.driver,
            "source": self.source,
        }


def detect_gpus() -> list[GpuInfo]:
    gpus: list[GpuInfo] = []

    nvidia = _run([
        "nvidia-smi",
        "--query-gpu=name,memory.total,driver_version",
        "--format=csv,noheader,nounits",
    ])
    for line in nvidia.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2:
            try:
                vram = int(float(parts[1]))
            except ValueError:
                vram = 0
            gpus.append(
                GpuInfo("nvidia", parts[0], vram, parts[2] if len(parts) > 2 else "", "nvidia-smi")
            )

    if not gpus:
        rocm = _run(["rocm-smi", "--showproductname", "--showmeminfo", "vram", "--json"])
        if rocm:
            try:
                data = json.loads(rocm)
                for key, value in data.items():
                    if not isinstance(value, dict):
                        continue
                    name = value.get("Card series") or value.get("Card SKU") or key
                    total = value.get("VRAM Total Memory (B)") or value.get("VRAM Total Used Memory (B)")
                    vram_mb = int(int(total) / (1024 * 1024)) if total else 0
                    gpus.append(GpuInfo("amd", str(name), vram_mb, "", "rocm-smi"))
            except (ValueError, TypeError):
                pass

    if not gpus and platform.system() == "Darwin" and platform.machine() == "arm64":
        # Apple silicon shares unified memory; report the recommended GPU budget.
        gpus.append(GpuInfo("apple", "Apple Silicon (unified memory)", 0, "", "platform"))

    if not gpus:
        smi = shutil.which("intel_gpu_top")
        if smi:
            gpus.append(GpuInfo("intel", "Intel integrated GPU", 0, "", "intel_gpu_top"))

    return gpus


def detect_cuda_devices() -> list[dict[str, Any]]:
    if not _HAS_TORCH:
        return []
    try:
        if not torch.cuda.is_available():  # type: ignore[attr-defined]
            return []
        found = []
        for index in range(torch.cuda.device_count()):  # type: ignore[attr-defined]
            props = torch.cuda.get_device_properties(index)  # type: ignore[attr-defined]
            found.append({
                "index": index,
                "name": props.name,
                "vramMb": int(props.total_memory / (1024 * 1024)),
                "capability": f"{props.major}.{props.minor}",
            })
        return found
    except Exception:
        return []


@dataclass
class HardwareReport:
    cpu: str
    cores: int
    ram_total_mb: int
    ram_available_mb: int
    gpus: list[GpuInfo]
    profile: str
    reasons: list[str] = field(default_factory=list)
    cuda: list[dict[str, Any]] = field(default_factory=list)
    ffmpeg: str | None = None
    platform: str = ""

    @property
    def vram_mb(self) -> int:
        return max((g.vram_mb for g in self.gpus), default=0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "cpu": self.cpu,
            "cores": self.cores,
            "ramTotalMb": self.ram_total_mb,
            "ramAvailableMb": self.ram_available_mb,
            "gpus": [g.as_dict() for g in self.gpus],
            "vramMb": self.vram_mb,
            "profile": self.profile,
            "reasons": self.reasons,
            "cuda": self.cuda,
            "ffmpeg": self.ffmpeg,
            "platform": self.platform,
        }


def choose_profile(vram_mb: int, ram_mb: int) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if config.HARDWARE_PROFILE in {"performance", "balanced", "compatibility"}:
        reasons.append(f"Profile pinned by PERSONA_HARDWARE_PROFILE={config.HARDWARE_PROFILE}.")
        return config.HARDWARE_PROFILE, reasons
    profile = "compatibility"
    if vram_mb >= 7000 and ram_mb >= 15000:
        profile = "performance"
        reasons.append(f"{vram_mb} MB VRAM and {ram_mb} MB RAM clear the 8 GB performance target.")
    elif vram_mb >= 3500 and ram_mb >= 12000:
        profile = "balanced"
        reasons.append(f"{vram_mb} MB VRAM supports 4-8 GB balanced inference.")
    else:
        if vram_mb == 0:
            reasons.append("No dedicated GPU detected; running the compatibility profile on CPU.")
        else:
            reasons.append(f"{vram_mb} MB VRAM is below the 4 GB balanced threshold.")
        if ram_mb < 15000:
            reasons.append(f"{ram_mb} MB system RAM is below the 16 GB target.")
    return profile, reasons


def _ffmpeg_path() -> str | None:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


def detect_hardware() -> HardwareReport:
    vm = psutil.virtual_memory()
    cpu = platform.processor() or platform.machine()
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as handle:
            for line in handle:
                if "model name" in line:
                    cpu = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass
    gpus = detect_gpus()
    cuda = detect_cuda_devices()
    for device in cuda:
        if not any(g.name == device["name"] for g in gpus):
            gpus.append(GpuInfo("nvidia", device["name"], device["vramMb"], "", "torch"))
    ram_mb = int(vm.total / (1024 * 1024))
    profile, reasons = choose_profile(
        max((g.vram_mb for g in gpus), default=0), ram_mb
    )
    return HardwareReport(
        cpu=cpu,
        cores=os.cpu_count() or 1,
        ram_total_mb=ram_mb,
        ram_available_mb=int(vm.available / (1024 * 1024)),
        gpus=gpus,
        profile=profile,
        reasons=reasons,
        cuda=cuda,
        ffmpeg=_ffmpeg_path(),
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
    )


# ---------------------------------------------------------------------------
# Model registry + budget enforcement
# ---------------------------------------------------------------------------

@dataclass
class ResidentModel:
    provider: str
    model: str
    vram_mb: int
    loaded_at: float
    last_used: float


class ResourceManager:
    """Serialises heavy work and keeps the resident model set inside budget."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._heavy = threading.Semaphore(max(1, config.MAX_CONCURRENT_JOBS))
        self._resident: dict[str, ResidentModel] = {}
        self._active_kind: str | None = None
        self._events: list[dict[str, Any]] = []
        self._hardware: HardwareReport | None = None

    # -- hardware ---------------------------------------------------------
    def hardware(self, refresh: bool = False) -> HardwareReport:
        with self._lock:
            if self._hardware is None or refresh:
                self._hardware = detect_hardware()
            else:
                vm = psutil.virtual_memory()
                self._hardware.ram_available_mb = int(vm.available / (1024 * 1024))
            return self._hardware

    # -- budget -----------------------------------------------------------
    def budget_mb(self) -> int:
        hw = self.hardware()
        if hw.vram_mb:
            # Leave headroom for the renderer/desktop compositor.
            return max(1024, int(hw.vram_mb * 0.85))
        # CPU-only path: budget from system RAM instead.
        return max(1500, int(hw.ram_total_mb * 0.45))

    def note_loaded(self, provider: str, model: str, vram_mb: int) -> None:
        with self._lock:
            key = f"{provider}:{model}"
            stamp = time.time()
            self._resident[key] = ResidentModel(provider, model, vram_mb, stamp, stamp)
            self._log("load", {"provider": provider, "model": model, "vramMb": vram_mb})

    def note_used(self, provider: str, model: str) -> None:
        with self._lock:
            entry = self._resident.get(f"{provider}:{model}")
            if entry:
                entry.last_used = time.time()

    def resident(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "provider": r.provider,
                    "model": r.model,
                    "vramMb": r.vram_mb,
                    "ageSeconds": round(time.time() - r.loaded_at, 1),
                    "idleSeconds": round(time.time() - r.last_used, 1),
                }
                for r in sorted(self._resident.values(), key=lambda x: x.last_used)
            ]

    def resident_mb(self) -> int:
        with self._lock:
            return sum(r.vram_mb for r in self._resident.values())

    def _log(self, event: str, data: dict[str, Any]) -> None:
        self._events.append({"at": time.time(), "event": event, **data})
        del self._events[:-80]

    def evict_idle(self, keep_provider: str | None = None, budget: int | None = None) -> list[str]:
        """Drop least-recently-used models until we are back inside budget."""
        evicted: list[str] = []
        budget = budget if budget is not None else self.budget_mb()
        with self._lock:
            entries = sorted(self._resident.values(), key=lambda r: r.last_used)
            for entry in entries:
                if self.resident_mb() <= budget:
                    break
                if keep_provider and entry.provider == keep_provider:
                    continue
                if time.time() - entry.last_used < 20:
                    continue  # still warm, do not thrash
                if entry.provider == "ollama":
                    self._ollama_unload(entry.model)
                self._resident.pop(f"{entry.provider}:{entry.model}", None)
                evicted.append(f"{entry.provider}:{entry.model}")
                self._log("evict", {"provider": entry.provider, "model": entry.model})
        return evicted

    @staticmethod
    def _ollama_unload(model: str) -> None:
        payload = json.dumps({"model": model, "keep_alive": 0}).encode()
        request = urllib.request.Request(
            f"{config.OLLAMA_URL}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(request, timeout=3).read()
        except (urllib.error.URLError, TimeoutError, OSError):
            pass

    def sync_ollama_resident(self) -> None:
        """Read Ollama's own loaded-model list so VRAM numbers are measured."""
        try:
            with urllib.request.urlopen(f"{config.OLLAMA_URL}/api/ps", timeout=2) as response:
                data = json.loads(response.read().decode())
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return
        with self._lock:
            for model in data.get("models", []):
                name = model.get("name") or model.get("model") or ""
                if not name:
                    continue
                size = int(model.get("size_vram") or model.get("size") or 0)
                key = f"ollama:{name}"
                if key not in self._resident:
                    stamp = time.time()
                    self._resident[key] = ResidentModel(
                        "ollama", name, int(size / (1024 * 1024)), stamp, stamp
                    )
                else:
                    self._resident[key].vram_mb = int(size / (1024 * 1024))

    # -- gates ------------------------------------------------------------
    def heavy_slot(self, kind: str):
        """Context manager that serialises heavy model work."""
        manager = self

        class _Slot:
            def __enter__(self):
                manager._heavy.acquire()
                with manager._lock:
                    manager._active_kind = kind
                manager.evict_idle()
                manager.sync_ollama_resident()
                return self

            def __exit__(self, *exc):
                with manager._lock:
                    manager._active_kind = None
                manager._heavy.release()
                return False

        return _Slot()

    def snapshot(self) -> dict[str, Any]:
        hw = self.hardware()
        process = psutil.Process()
        try:
            rss_mb = int(process.memory_info().rss / (1024 * 1024))
        except psutil.Error:
            rss_mb = 0
        with self._lock:
            active = self._active_kind
            events = list(self._events[-20:])
        self.sync_ollama_resident()
        return {
            "hardware": hw.as_dict(),
            "budgetMb": self.budget_mb(),
            "resident": self.resident(),
            "residentMb": self.resident_mb(),
            "activeTask": active,
            "serverRssMb": rss_mb,
            "humanReadableThreads": threading.active_count(),
            "events": events,
        }


resources = ResourceManager()
