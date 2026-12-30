"""Language-model providers.

There is deliberately no simulated model here. Each provider is a real client
for a real server; `resolve()` returns `None` and `capability_report()` explains
exactly what is missing when none of them is reachable.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterator

from .. import config
from ..hardware import resources


@dataclass
class ChatMessage:
    role: str
    content: str


class LLMProvider:
    id: str = "none"
    label: str = "none"
    model: str = ""

    def available(self) -> bool:
        raise NotImplementedError

    def stream(self, messages: list[ChatMessage], *, temperature: float | None = None,
               max_tokens: int | None = None) -> Iterator[str]:
        raise NotImplementedError

    def complete(self, messages: list[ChatMessage], *, temperature: float | None = None,
                 max_tokens: int | None = None) -> str:
        return "".join(self.stream(messages, temperature=temperature, max_tokens=max_tokens))

    def info(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "model": self.model}


class OllamaProvider(LLMProvider):
    id = "ollama"
    label = "Ollama (local)"

    def __init__(self, model: str) -> None:
        self.base = config.OLLAMA_URL
        self.model = model

    def models(self) -> list[str]:
        try:
            with urllib.request.urlopen(f"{self.base}/api/tags", timeout=3) as response:
                data = json.loads(response.read().decode())
            return [m.get("name") or m.get("model") for m in data.get("models", []) if m.get("name") or m.get("model")]
        except Exception:
            return []

    def available(self) -> bool:
        models = self.models()
        if not models:
            return False
        if self.model not in models:
            # Allow implicit ":latest" matching.
            for candidate in models:
                if candidate.split(":")[0] == self.model.split(":")[0]:
                    self.model = candidate
                    break
            else:
                self.model = models[0]
        return True

    def stream(self, messages, *, temperature=None, max_tokens=None):
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
            "options": {
                "temperature": config.LLM_TEMPERATURE if temperature is None else temperature,
                "top_p": 0.92,
                "num_predict": config.LLM_MAX_TOKENS if max_tokens is None else max_tokens,
                "repeat_penalty": 1.08,
            },
            "keep_alive": "10m",
        }
        request = urllib.request.Request(
            f"{self.base}/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        resources.note_used("ollama", self.model)
        with urllib.request.urlopen(request, timeout=300) as response:
            for raw in response:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError:
                    continue
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                content = (chunk.get("message") or {}).get("content") or ""
                if content:
                    yield content
                if chunk.get("done"):
                    break


class OpenAICompatibleProvider(LLMProvider):
    """Works with OpenAI, LM Studio, vLLM, llama.cpp server, OpenRouter, ..."""

    id = "openai"

    def __init__(self, base_url: str, api_key: str, model: str, label: str = "OpenAI-compatible") -> None:
        self.base = base_url.rstrip("/")
        self.key = api_key
        self.model = model
        self.label = label

    def available(self) -> bool:
        if not self.base:
            return False
        if "api.openai.com" in self.base and not self.key:
            return False
        return True

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        return headers

    def stream(self, messages, *, temperature=None, max_tokens=None):
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
            "temperature": config.LLM_TEMPERATURE if temperature is None else temperature,
            "max_tokens": config.LLM_MAX_TOKENS if max_tokens is None else max_tokens,
        }
        request = urllib.request.Request(
            f"{self.base}/chat/completions",
            data=json.dumps(payload).encode(),
            headers=self._headers(),
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=300) as response:
            for raw in response:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content") or ""
                if content:
                    yield content


class LlamaCppProvider(OpenAICompatibleProvider):
    id = "llamacpp"
    label = "llama.cpp server (local)"

    def __init__(self, base_url: str, model: str) -> None:
        super().__init__(base_url, "", model, label="llama.cpp server (local)")


def _ollama_candidates() -> list[OllamaProvider]:
    models = OllamaProvider(config.OLLAMA_MODEL).models()
    if not models:
        return []
    preferred = config.OLLAMA_MODEL
    ordered: list[str] = []
    if preferred in models:
        ordered.append(preferred)
    else:
        for candidate in models:
            if candidate.split(":")[0] == preferred.split(":")[0]:
                ordered.append(candidate)
                break
    ordered.extend([m for m in models if m not in ordered])
    return [OllamaProvider(model) for model in ordered[:4]]


def candidates(explicit: str | None = None) -> list[LLMProvider]:
    wanted = (explicit or config.LLM_PROVIDER or "auto").lower()
    found: list[LLMProvider] = []
    if wanted in {"auto", "ollama"}:
        found.extend(_ollama_candidates())
    if wanted in {"auto", "openai"} and config.OPENAI_API_KEY and config.OPENAI_BASE_URL:
        found.append(OpenAICompatibleProvider(
            config.OPENAI_BASE_URL, config.OPENAI_API_KEY, config.OPENAI_MODEL, "OpenAI-compatible (cloud)"
        ))
    if wanted in {"auto", "llamacpp"} and config.LLAMACPP_URL:
        found.append(LlamaCppProvider(config.LLAMACPP_URL, config.LLAMACPP_MODEL))
    if wanted == "openai" and not found:
        found.append(OpenAICompatibleProvider(
            config.OPENAI_BASE_URL, config.OPENAI_API_KEY, config.OPENAI_MODEL, "OpenAI-compatible (cloud)"
        ))
    return found


_cached: tuple[float, LLMProvider | None] = (0.0, None)


def resolve(force: bool = False) -> LLMProvider | None:
    global _cached
    now = time.time()
    if not force and now - _cached[0] < 20:
        return _cached[1]
    provider = None
    for candidate in candidates():
        try:
            if candidate.available():
                provider = candidate
                break
        except Exception:
            continue
    _cached = (now, provider)
    return provider


def reset_cache() -> None:
    global _cached
    _cached = (0.0, None)


def capability_report() -> dict[str, Any]:
    provider = resolve(force=True)
    ollama_models = OllamaProvider(config.OLLAMA_MODEL).models()
    report = {
        "active": provider.info() if provider else None,
        "mode": "llm" if provider else "grounded",
        "ollama": {
            "url": config.OLLAMA_URL,
            "reachable": bool(ollama_models),
            "models": ollama_models[:24],
            "requestedModel": config.OLLAMA_MODEL,
            "installed": bool(ollama_models),
            "detail": (
                f"Ollama is serving {len(ollama_models)} model(s)."
                if ollama_models
                else f"No Ollama server answered at {config.OLLAMA_URL}. "
                "Install from https://ollama.com, run `ollama serve`, then `ollama pull "
                f"{config.OLLAMA_MODEL}`."
            ),
        },
        "openaiCompatible": {
            "baseUrl": config.OPENAI_BASE_URL,
            "model": config.OPENAI_MODEL,
            "hasKey": bool(config.OPENAI_API_KEY),
            "detail": (
                "Cloud provider configured."
                if config.OPENAI_API_KEY
                else "Set PERSONA_OPENAI_API_KEY (and optional PERSONA_OPENAI_BASE_URL / "
                "PERSONA_OPENAI_MODEL) to enable a cloud language model."
            ),
        },
        "llamacpp": {
            "url": config.LLAMACPP_URL or None,
            "model": config.LLAMACPP_MODEL,
            "detail": (
                "llama.cpp server configured."
                if config.LLAMACPP_URL
                else "Set PERSONA_LLAMACPP_URL to a running `llama-server` "
                "(for example http://127.0.0.1:8080/v1) to use a local GGUF model."
            ),
        },
    }
    if not provider:
        report["fallback"] = {
            "id": "grounded",
            "label": "Grounded responder (no language model)",
            "detail": (
                "No LLM is reachable, so replies are composed deterministically from the "
                "retrieved evidence and measured speech habits. This is real retrieval and "
                "real style matching, but it is not generative language modelling — it is "
                "labelled 'grounded' everywhere in the UI."
            ),
        }
    return report
