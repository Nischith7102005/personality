"""End-to-end smoke test against a running Persona engine.

    ./backend/.venv/bin/python scripts/smoke_test.py [base_url]

Creates a digital human, uploads a chat export, a journal, a photograph and a
recording, waits for the real processing jobs, then exercises retrieval, chat
streaming, speech planning, memory persistence and the fidelity report. Exits
non-zero if any step fails.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

passed: list[str] = []
failed: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        passed.append(name)
        print(f"  ok   {name}" + (f" — {detail}" if detail else ""))
    else:
        failed.append(name)
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    client = httpx.Client(base_url=BASE, timeout=180)

    print("\n== system ==")
    health = client.get("/api/health").json()
    check("health", health.get("status") == "ok", f"profile={health.get('hardwareProfile')} ffmpeg={bool(health.get('ffmpeg'))}")
    system = client.get("/api/system").json()
    check("capabilities", "llm" in system and "tts" in system)
    print(f"       llm active: {system['llm']['active'] or 'none (grounded)'}")
    print(f"       tts: {system['tts']['active']} / asr: {system['asr']['active']} / embedder: {system['embedder']['active']}")

    print("\n== create digital human ==")
    created = client.post("/api/persons", json={
        "name": "Aarav Mehta",
        "description": "Product designer in Bengaluru who researches how people use software.",
        "pronouns": "he",
        "consent_statement": "I am Aarav and I authorise this reconstruction of my own material.",
        "consented_by": "Aarav Mehta",
    }).json()
    person_id = created["person"]["id"]
    check("person created", bool(person_id), person_id)
    check("consent recorded", len(created["consents"]) >= 1)

    print("\n== upload material ==")
    uploads = [
        ("whatsapp_chat.txt", "text/plain"),
        ("journal.md", "text/markdown"),
        ("portrait.jpg", "image/jpeg"),
        ("voice_sample.wav", "audio/wav"),
    ]
    job_ids = []
    for filename, mime in uploads:
        path = FIXTURES / filename
        with path.open("rb") as handle:
            response = client.post(
                f"/api/persons/{person_id}/assets",
                files={"file": (filename, handle, mime)},
            )
        check(f"upload {filename}", response.status_code == 200, f"HTTP {response.status_code}")
        if response.status_code == 200:
            payload = response.json()
            if payload.get("job"):
                job_ids.append(payload["job"]["id"])

    print("\n== processing ==")
    deadline = time.time() + 240
    last_state = ""
    while time.time() < deadline:
        summary = client.get(f"/api/persons/{person_id}/jobs").json()
        state = json.dumps(summary["summary"], sort_keys=True)
        if state != last_state:
            counts = summary["summary"]["counts"]
            active = summary["summary"].get("active")
            print(f"       jobs {counts}" + (f" · {active['label']} [{active['stage']}]" if active else ""))
            last_state = state
        if summary["summary"]["pending"] == 0:
            break
        time.sleep(1.0)
    jobs = client.get(f"/api/persons/{person_id}/jobs").json()["jobs"]
    errors = [job for job in jobs if job["status"] == "error"]
    check("all jobs finished", not errors, "; ".join(f"{e['label']}: {e['error']}" for e in errors)[:300])
    for job in jobs:
        print(f"       {job['kind']:<9} {job['status']:<6} {job['stage']}")

    print("\n== extracted identity ==")
    profile_payload = client.get(f"/api/persons/{person_id}/profile").json()
    profile = profile_payload["profile"]
    summary = profile.get("evidenceSummary", {})
    check("evidence extracted", summary.get("total", 0) >= 8, f"{summary.get('total')} facts")
    check("communication measured", bool(profile.get("communication", {}).get("style", {}).get("measured")),
          f"avgWords={profile.get('communication', {}).get('style', {}).get('avgWords')}")
    check("appearance measured", bool(profile.get("appearance", {}).get("available")),
          f"skin={profile.get('appearance', {}).get('skin')}")
    check("voice measured", bool(profile.get("voice", {}).get("available")),
          f"pitch={profile.get('voice', {}).get('pitchHz')}Hz syl={profile.get('voice', {}).get('syllableRate')}/s")
    check("avatar spec", profile.get("avatar", {}).get("source") in {"measured", "default"},
          json.dumps(profile.get("avatar", {}).get("colors", {})))

    identity = profile["identity"]
    print(f"       role={identity.get('role')!r} location={identity.get('location')!r} edu={identity.get('education')!r}")
    print(f"       interests={[i['label'] for i in profile['communication']['interests'][:5]]}")
    print(f"       opinions={len(profile['communication']['opinions'])} relationships={len(profile['relationships'])} memories={len(profile['memories'])}")
    print(f"       traits={[(t['name'], t['value']) for t in profile['personality']['traits'][:5]]}")

    print("\n== retrieval ==")
    search = client.get(f"/api/persons/{person_id}/memories/search", params={"q": "what helped you clear your head"}).json()
    top = search["results"][0]["text"] if search["results"] else ""
    check("semantic recall", "cycl" in top.lower() or "bengaluru" in top.lower(), top[:90])

    print("\n== conversation ==")
    greeting = client.get(f"/api/persons/{person_id}/greeting").json()
    check("greeting", bool(greeting.get("greeting")), greeting.get("greeting"))

    conversation_id = None
    reply_text = ""
    events = []
    with client.stream("POST", f"/api/persons/{person_id}/chat/stream",
                       json={"message": "hey, what have you been up to?"}) as response:
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            events.append(event)
            if event["type"] == "done":
                conversation_id = event["conversationId"]
                reply_text = event["text"]
    check("stream produced reply", bool(reply_text), reply_text[:110])
    check("streamed deltas", any(e["type"] == "delta" for e in events), f"{len(events)} events")
    done = next((e for e in events if e["type"] == "done"), {})
    print(f"       provider={done.get('provider')} latency={done.get('latencyMs')}ms visemes={len(done.get('visemes', []))}")
    print(f"       reply: {reply_text}")

    recall = ""
    with client.stream("POST", f"/api/persons/{person_id}/chat/stream",
                       json={"message": "what helped you clear your head?", "conversation_id": conversation_id}) as response:
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            if event["type"] == "done":
                recall = event["text"]
    check("memory-grounded answer", "cycl" in recall.lower() or "bengaluru" in recall.lower(), recall[:120])

    unknown = ""
    with client.stream("POST", f"/api/persons/{person_id}/chat/stream",
                       json={"message": "what is my mother's maiden name?", "conversation_id": conversation_id}) as response:
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            if event["type"] == "done":
                unknown = event["text"]
    check("admits unknown", any(word in unknown.lower() for word in ["don't", "dont", "not in", "no idea", "not have"]), unknown[:120])

    print("\n== user memory across turns ==")
    with client.stream("POST", f"/api/persons/{person_id}/chat/stream",
                       json={"message": "my name is Rohan and I live in Chennai", "conversation_id": conversation_id}) as response:
        for _ in response.iter_lines():
            pass
    facts = client.get(f"/api/persons/{person_id}/memories").json()["digest"]["userFacts"]
    check("user fact stored", any("Rohan" in f["text"] for f in facts), f"{len(facts)} user facts")

    print("\n== speech ==")
    spoken = client.post(f"/api/persons/{person_id}/speak", json={"text": "yeah, 42km around bengaluru."}).json()
    check("speech plan", spoken.get("mode") in {"audio", "script"} and len(spoken.get("visemes", [])) > 5,
          f"mode={spoken.get('mode')} provider={spoken.get('provider')} visemes={len(spoken.get('visemes', []))}")

    print("\n== fidelity ==")
    report = client.post(f"/api/persons/{person_id}/fidelity").json()["report"]
    check("retrieval measured", report["measured"]["retrieval"].get("measured"), str(report["measured"]["retrieval"].get("top3")))
    check("style measured", report["measured"]["style"].get("measured"), str(report["measured"]["style"].get("lengthScore")))
    check("grounding measured", report["measured"]["grounding"].get("measured"), str(report["measured"]["grounding"].get("rate")))
    check("subjective left to humans", report["subjective"]["status"] == "requires human rating")
    print(f"       composite={report.get('composite')} retrievalTop3={report['measured']['retrieval'].get('top3')} "
          f"styleLength={report['measured']['style'].get('lengthScore')} vocab={report['measured']['style'].get('vocabularyOverlap')} "
          f"grounding={report['measured']['grounding'].get('rate')}")

    print("\n== persistence ==")
    reloaded = client.get(f"/api/persons/{person_id}").json()
    check("conversation persisted", reloaded["conversationCount"] >= 1)
    check("memories persisted", reloaded["memory"]["total"] > 0, f"{reloaded['memory']['total']} memories")
    diagnostics = client.get("/api/system/diagnostics").json()
    check("diagnostics honest", "resident" in diagnostics and "hardware" in diagnostics,
          f"ram={diagnostics['hardware']['ramTotalMb']}MB vram={diagnostics['hardware']['vramMb']}MB")

    print(f"\n{len(passed)} passed, {len(failed)} failed")
    if failed:
        print("failed:", ", ".join(failed))
        return 1
    print(f"\nperson_id={person_id}  conversation_id={conversation_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
