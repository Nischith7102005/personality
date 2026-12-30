"""Seed one demo digital human so a fresh install has something to talk to.

    ./backend/.venv/bin/python scripts/seed_demo.py [base_url]

The fixtures in ``scripts/fixtures`` are synthetic: a written journal, a small
chat export, a generated portrait and a short synthesised recording. Uploading
them here runs exactly the same pipeline a real user's material would run —
transcription, speaker stats, face analysis, evidence extraction, memory
building, avatar specification — so the demo persona is measured, not mocked.

Idempotent: if a persona called "Aarav Mehta (demo)" already exists it is left
alone and its id is printed.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
DEMO_NAME = "Aarav Mehta (demo)"

UPLOADS = [
    ("journal.md", "text/markdown"),
    ("whatsapp_chat.txt", "text/plain"),
    ("portrait.jpg", "image/jpeg"),
    ("voice_sample.wav", "audio/wav"),
]


def wait_for_jobs(client: httpx.Client, person_id: str, timeout: float = 240.0) -> list[dict]:
    deadline = time.time() + timeout
    last: list[dict] = []
    while time.time() < deadline:
        payload = client.get(f"/api/persons/{person_id}/jobs").json()
        last = payload["jobs"]
        summary = payload["summary"]
        counts = summary["counts"]
        done = counts.get("done", 0)
        total = sum(counts.values())
        print(
            f"\r  jobs {done}/{total} done · {summary['pending']} running"
            f" · {summary['failed']} failed",
            end="",
            flush=True,
        )
        if summary["pending"] == 0:
            print()
            return last
        time.sleep(1.5)
    print("\n  warning: jobs are still running; continuing with partial results")
    return last


def main() -> int:
    if not FIXTURES.joinpath("journal.md").exists():
        print("Fixtures are missing. Run: ./backend/.venv/bin/python scripts/make_fixtures.py")
        return 1

    with httpx.Client(base_url=BASE, timeout=180) as client:
        try:
            system = client.get("/api/system").json()
        except httpx.HTTPError as exc:
            print(f"The engine is not reachable at {BASE}: {exc}")
            print("Start it with: npm start")
            return 1

        print(f"engine profile: {system['hardware']['profile']}")
        print(f"llm: {system['llm']['active'] or 'none (grounded)'} · tts: {system['tts']['active']}")

        existing = client.get("/api/persons").json()["persons"]
        for person in existing:
            if person["name"] == DEMO_NAME:
                print(f"demo persona already exists: {person['id']}")
                print(f"open  {BASE.replace(':8787', ':5173')}/  and choose {DEMO_NAME}")
                return 0

        created = client.post(
            "/api/persons",
            json={
                "name": DEMO_NAME,
                "description": (
                    "Product designer in Bengaluru. Demo persona built from synthetic "
                    "fixtures to exercise the full pipeline."
                ),
                "pronouns": "he",
                "consent_statement": (
                    "This is synthetic demo material generated for testing; the person "
                    "depicted does not exist and no real individual's data is used."
                ),
                "consented_by": "demo fixtures",
            },
        )
        created.raise_for_status()
        person_id = created.json()["person"]["id"]
        print(f"created {person_id}")

        for filename, mime in UPLOADS:
            path = FIXTURES / filename
            with path.open("rb") as handle:
                response = client.post(
                    f"/api/persons/{person_id}/assets",
                    files={"file": (filename, handle, mime)},
                )
            if response.status_code != 200:
                print(f"  upload failed for {filename}: {response.status_code} {response.text[:200]}")
                return 1
            print(f"  uploaded {filename}")

        jobs = wait_for_jobs(client, person_id)
        failed = [job for job in jobs if job["status"] == "error"]
        for job in failed:
            print(f"  job failed: {job['label']} — {job.get('error')}")

        detail = client.get(f"/api/persons/{person_id}").json()
        profile = detail.get("profile") or {}
        identity = profile.get("identity", {})
        evidence = profile.get("evidenceSummary", {})
        voice = profile.get("voice", {})
        print()
        print(f"persona   {detail['person']['name']} ({person_id})")
        print(f"identity  {identity.get('firstName')} · {identity.get('pronouns')}")
        print(f"evidence  {evidence.get('total', 0)} facts from {len(detail.get('assets', []))} assets")
        if voice.get("available"):
            print(
                f"voice     {voice.get('recordings')} recording(s), "
                f"{voice.get('totalSeconds')}s, pitch {round(voice.get('pitchHz') or 0)} Hz"
            )
        else:
            print("voice     no measurable recording yet")

        greeting = client.get(f"/api/persons/{person_id}/greeting").json()
        print(f"greeting  “{greeting['greeting']}”")
        print()
        print("Open the studio, pick the persona and press Enter environment.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
