"""Generate deterministic test fixtures for the smoke test.

Everything here is synthetic on purpose: a WhatsApp-style export, a journal,
a synthetic portrait with a skin-coloured face region, and a synthetic voiced
signal with a known fundamental (120 Hz) and syllable rhythm (~4/s) so the
analysers can be checked against ground truth.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent / "fixtures"

WHATSAPP = """[12/03/2024, 9:41:02 PM] Priya Menon: hey are you around
[12/03/2024, 9:42:10 PM] Aarav Mehta: yeah just wrapped up, whats up
[12/03/2024, 9:42:35 PM] Priya Menon: did you end up going cycling
[12/03/2024, 9:43:01 PM] Aarav Mehta: haha yeah. 42km around bengaluru. cleared my head completely
[12/03/2024, 9:43:20 PM] Priya Menon: you're insane
[12/03/2024, 9:43:44 PM] Aarav Mehta: honestly it's the only thing that works. i can't sit still otherwise
[12/03/2024, 9:44:02 PM] Priya Menon: are you coming to amma's on sunday
[12/03/2024, 9:44:30 PM] Aarav Mehta: obviously. i'm not missing her filter coffee
[12/03/2024, 9:45:10 PM] Priya Menon: she asked about your new job
[12/03/2024, 9:45:44 PM] Aarav Mehta: tell her it's good. i'm a product designer at Fieldnote now, working on the research tools
[12/03/2024, 9:46:12 PM] Priya Menon: and you like it?
[12/03/2024, 9:46:50 PM] Aarav Mehta: i love it. i get to sit with people and watch them struggle with software all day. it's the best part
[12/03/2024, 9:47:20 PM] Priya Menon: you're weird
[12/03/2024, 9:47:41 PM] Aarav Mehta: thanks 😂
[12/03/2024, 9:48:02 PM] Priya Menon: i think you should write about it
[12/03/2024, 9:48:30 PM] Aarav Mehta: i've been thinking about that actually. i believe most design writing is useless because nobody tests anything
[12/03/2024, 9:49:00 PM] Priya Menon: do it then
[12/03/2024, 9:49:30 PM] Aarav Mehta: maybe. i always carry a notebook for exactly this and then never open it
[12/03/2024, 9:50:12 PM] Priya Menon: classic
[12/03/2024, 9:50:44 PM] Aarav Mehta: shut up 😅
[12/03/2024, 9:51:20 PM] Priya Menon: ok going to sleep. call me tomorrow?
[12/03/2024, 9:51:50 PM] Aarav Mehta: yeah. good night
[12/03/2024, 9:52:10 PM] Priya Menon: <Media omitted>
[12/03/2024, 9:52:20 PM] Aarav Mehta: lol
[13/03/2024, 8:02:00 AM] Priya Menon: morning. did you sleep
[13/03/2024, 8:05:12 AM] Aarav Mehta: barely. i was reading about how people use spreadsheets as databases and now i have opinions
[13/03/2024, 8:05:40 AM] Priya Menon: of course you do
[13/03/2024, 8:06:02 AM] Aarav Mehta: it's a real problem! i'm serious
[13/03/2024, 8:06:40 AM] Priya Menon: you're never serious
[13/03/2024, 8:07:10 AM] Aarav Mehta: i'm extremely serious. ask my notebook
"""

JOURNAL = """My name is Aarav Mehta. I am a product designer based in Bengaluru, India.

I grew up in Malleswaram, in a house with a red gate that never closed properly. My mother is Lakshmi and she still lives there. My sister Priya moved to Goa three years ago and calls me every Sunday.

I studied at National Institute of Design. I graduated in 2016 and my first job was at a small studio where I learned to hate unnecessary meetings.

I love cycling around Bengaluru when I want to clear my head. I used to cycle to Nandi Hills at 5am with a group of friends, back in 2019. I enjoy filter coffee, reading design books, and learning about new technology.

I believe the best interfaces feel almost invisible. I think most products fail because nobody watched a real person use them.

My father passed away in 2018. I still keep his fountain pen on my desk. I remember the day he taught me to ride a bike near Sankey Tank.

I am curious, a bit restless, and I joke that I have the attention span of a golden retriever. My friends say I am warm but I mostly just talk a lot.
"""


def make_portrait(path: Path) -> None:
    width, height = 720, 720
    image = Image.new("RGB", (width, height), (52, 58, 74))
    draw = ImageDraw.Draw(image)
    for y in range(height):
        shade = int(28 + (y / height) * 46)
        draw.line([(0, y), (width, y)], fill=(shade, shade + 6, shade + 20))
    # shoulders
    draw.ellipse([110, 520, 610, 900], fill=(58, 62, 78))
    # neck
    draw.rectangle([320, 430, 400, 560], fill=(176, 126, 98))
    # face (skin tone inside the YCbCr skin range)
    draw.ellipse([210, 150, 510, 500], fill=(206, 152, 116))
    # ears
    draw.ellipse([192, 270, 232, 350], fill=(198, 144, 110))
    draw.ellipse([488, 270, 528, 350], fill=(198, 144, 110))
    # hair
    draw.ellipse([200, 120, 520, 300], fill=(38, 30, 26))
    draw.rectangle([200, 240, 520, 268], fill=(38, 30, 26))
    # eyes + brows
    for cx in (290, 430):
        draw.ellipse([cx - 34, 288, cx + 34, 330], fill=(240, 236, 230))
        draw.ellipse([cx - 14, 296, cx + 14, 324], fill=(74, 52, 34))
        draw.ellipse([cx - 6, 302, cx + 6, 318], fill=(16, 14, 14))
        draw.ellipse([cx - 4, 304, cx + 2, 312], fill=(245, 245, 245))
        draw.line([(cx - 36, 272), (cx + 36, 266)], fill=(40, 32, 28), width=9)
    # nose + lips
    draw.polygon([(360, 330), (348, 386), (372, 386)], fill=(190, 136, 102))
    draw.ellipse([316, 408, 404, 442], fill=(158, 88, 82))
    image = image.filter(ImageFilter.GaussianBlur(1.1))
    image.save(path, quality=92)


def make_voice(path: Path, seconds: float = 6.0, f0: float = 120.0, syllable_hz: float = 4.0) -> None:
    sr = 16000
    t = np.arange(int(sr * seconds)) / sr
    signal = np.zeros_like(t)
    # Syllable envelope: 4 amplitude bursts per second with 25% closure.
    envelope = 0.55 + 0.45 * np.sin(2 * math.pi * syllable_hz * t - math.pi / 2)
    envelope = np.clip(envelope, 0.04, 1.0)
    # Slight downward pitch drift makes the pitch tracker's std non-zero.
    pitch = f0 * (1.0 - 0.05 * (t / seconds))
    phase = 2 * math.pi * np.cumsum(pitch) / sr
    for harmonic in range(1, 22):
        freq = harmonic * f0
        formant_gain = (
            math.exp(-((freq - 700) ** 2) / (2 * 130 ** 2))
            + 0.7 * math.exp(-((freq - 1200) ** 2) / (2 * 160 ** 2))
            + 0.4 * math.exp(-((freq - 2600) ** 2) / (2 * 220 ** 2))
            + 0.12
        )
        signal += formant_gain / harmonic * np.sin(harmonic * phase)
    signal *= envelope
    noise = np.random.default_rng(7).normal(0, 0.004, signal.size)
    # A pause so pause detection has something real to find.
    start, end = int(sr * 2.6), int(sr * 3.3)
    signal[start:end] *= 0.01
    signal = signal / (np.max(np.abs(signal)) + 1e-9) * 0.72
    pcm = (np.clip(signal + noise, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(pcm.tobytes())


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "whatsapp_chat.txt").write_text(WHATSAPP, encoding="utf-8")
    (ROOT / "journal.md").write_text(JOURNAL, encoding="utf-8")
    make_portrait(ROOT / "portrait.jpg")
    make_voice(ROOT / "voice_sample.wav")
    print(f"fixtures written to {ROOT}")


if __name__ == "__main__":
    main()
