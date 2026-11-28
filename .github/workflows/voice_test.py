"""Voice clone test: reads a script in a cloned voice (Chatterbox) so you can listen and judge.
Run by the 'Voice Clone Test' workflow. It makes audio only. No video, nothing is posted."""
import glob
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np
import soundfile as sf
import torch

# The runner has no graphics card. Make sure every model file loads on the CPU.
_real_load = torch.load


def _cpu_load(*args, **kwargs):
    kwargs.setdefault("map_location", torch.device("cpu"))
    return _real_load(*args, **kwargs)


torch.load = _cpu_load

from chatterbox.tts import ChatterboxTTS  # noqa: E402  (must come after the patch above)

EXTS = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac", ".opus")
REF_SECONDS = 20          # Chatterbox only listens to the first few seconds, so 20 is plenty
SEED = 1234
OUT = "voice_samples"
os.makedirs(OUT, exist_ok=True)


def find_sample():
    """The recording to copy the voice from: the file typed in the workflow, else the first file in voice/."""
    wanted = os.environ.get("SAMPLE", "").strip()
    if wanted:
        for path in (wanted, os.path.join("voice", wanted)):
            if os.path.isfile(path):
                return path
        have = ", ".join(sorted(os.listdir("voice"))) if os.path.isdir("voice") else "no voice/ folder"
        sys.exit(f"VOICE TEST FAILED: could not find '{wanted}'. Files in voice/: {have}")
    files = sorted(f for f in glob.glob("voice/*") if f.lower().endswith(EXTS))
    if not files:
        sys.exit("VOICE TEST FAILED: put a recording of the voice in a folder called voice/ in the repo, then run again.")
    return files[0]


def read_text():
    text = os.environ.get("TEXT", "").strip()
    if not text and os.path.isfile("test_script.txt"):
        with open("test_script.txt", encoding="utf-8") as f:
            text = f.read().strip()
    if not text:
        sys.exit("VOICE TEST FAILED: no text to read. Fill the text box or add test_script.txt.")
    return text


def parse_settings(raw):
    """'0.5:0.5,0.4:0.3' becomes [(0.5, 0.5), (0.4, 0.3)]. Each pair is expressiveness:pace-control."""
    out = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            e, c = part.split(":")
            out.append((float(e), float(c)))
        except ValueError:
            print(f"Skipping setting '{part}'. Write it like 0.5:0.5")
    return out or [(0.5, 0.5)]


def split_text(text, limit=240):
    """Chatterbox does best with short pieces, so the script is read a few sentences at a time."""
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.replace("\n", " ").strip()) if s]
    pieces, cur = [], ""
    for s in sentences:
        if cur and len(cur) + 1 + len(s) > limit:
            pieces.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        pieces.append(cur)
    return pieces


sample = find_sample()
text = read_text()
settings = parse_settings(os.environ.get("SETTINGS", ""))
pieces = split_text(text)
print(f"Voice sample: {sample}")
print(f"Script: {len(text.split())} words, read in {len(pieces)} pieces. Settings to try: {settings}\n")

# Clean copy of the recording: one channel, first 20 seconds, even volume
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", sample, "-t", str(REF_SECONDS), "-ac", "1",
                "-af", "highpass=f=70,loudnorm=I=-20:TP=-2:LRA=11,aresample=24000", "reference.wav"], check=True)
shutil.copy("reference.wav", os.path.join(OUT, "00_original_recording.wav"))

model = ChatterboxTTS.from_pretrained(device="cpu")
made = 0
for i, (exag, cfg) in enumerate(settings, 1):
    try:
        t0 = time.time()
        torch.manual_seed(SEED)
        model.prepare_conditionals("reference.wav", exaggeration=exag)
        parts = []
        for n, piece in enumerate(pieces, 1):
            wav = model.generate(piece, exaggeration=exag, cfg_weight=cfg)
            parts.append(wav.squeeze(0).detach().cpu().numpy().astype(np.float32))
            parts.append(np.zeros(int(model.sr * 0.25), dtype=np.float32))
            print(f"  setting {i}: piece {n} of {len(pieces)} done ({time.time() - t0:.0f}s so far)")
        audio = np.concatenate(parts[:-1])
        path = os.path.join(OUT, f"clone_{i}_expressive{exag:g}_pace{cfg:g}.wav")
        sf.write(path, audio, model.sr)
        made += 1
        secs = len(audio) / model.sr
        print(f"OK  setting {i} ({exag:g}:{cfg:g}): {secs:.1f}s of audio made in {time.time() - t0:.0f}s\n")
    except Exception as e:
        print(f"FAILED  setting {i} ({exag:g}:{cfg:g}): {type(e).__name__}: {e}\n")

print(f"{made} of {len(settings)} versions made. Download the 'clone-test' file from the bottom of this run.")
if made == 0:
    sys.exit(1)
