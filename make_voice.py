"""Reads an ad script (scripts/ad1.txt), speaks every line in the cloned voice, and writes
build/<name>/voice.wav and build/<name>/timeline.json (when each line is spoken, when media and sounds happen).
Lines already spoken before (same words, same voice, same settings) are reused, so small edits are fast."""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys

import numpy as np
import soundfile as sf

SR = 24000                 # Chatterbox sample rate
SEED = 1234
GAP = 0.35                 # seconds of silence between lines
BUILTIN_SFX = {"whoosh", "boom", "ding", "pop", "riser", "tick"}
AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac", ".opus")
MARK = re.compile(r"^\[\s*(SHOW|HIDE|SFX|PAUSE|MUSIC)\s*(?::\s*(.*?))?\s*\]$", re.I)
CACHE = os.path.join("build", "cache_lines")


def find_by_stem(folder, name, exts=None):
    direct = os.path.join(folder, name)
    if os.path.isfile(direct):
        return direct
    stem = os.path.splitext(name)[0].lower()
    for p in sorted(glob.glob(os.path.join(folder, "*"))):
        base, ext = os.path.splitext(os.path.basename(p))
        if base.lower() == stem and (exts is None or ext.lower() in exts):
            return p
    return None


def find_sample():
    wanted = os.environ.get("SAMPLE", "").strip()
    if wanted:
        for path in (wanted, os.path.join("voice", wanted)):
            if os.path.isfile(path):
                return path
        sys.exit(f"VOICE FAILED: could not find '{wanted}' in voice/")
    files = sorted(f for f in glob.glob("voice/*") if f.lower().endswith(AUDIO_EXTS))
    if not files:
        sys.exit("VOICE FAILED: put the voice recording in voice/ first.")
    return files[0]


def parse_script(path):
    """Narration lines are spoken. Marker lines like [SHOW: graph1.png] act at the start of the next spoken line."""
    events = []
    with open(path, encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            m = MARK.match(s)
            if not m:
                if s.startswith("["):
                    sys.exit(f"SCRIPT PROBLEM on line {n}: '{s}' looks like a marker but is not one I know. "
                             "Use SHOW, HIDE, SFX, PAUSE or MUSIC.")
                events.append(("LINE", s))
                continue
            kind, arg = m.group(1).upper(), (m.group(2) or "").strip()
            if kind in ("SHOW", "SFX", "MUSIC", "PAUSE") and not arg:
                sys.exit(f"SCRIPT PROBLEM on line {n}: [{kind}] needs a value, like [{kind}: name]")
            if kind == "SHOW" and not find_by_stem("media", arg):
                sys.exit(f"SCRIPT PROBLEM on line {n}: media file '{arg}' is not in the media/ folder")
            if kind == "SFX" and not (find_by_stem("sfx", arg, AUDIO_EXTS) or os.path.splitext(arg)[0].lower() in BUILTIN_SFX):
                sys.exit(f"SCRIPT PROBLEM on line {n}: sound '{arg}' is not in sfx/ and is not one of: {', '.join(sorted(BUILTIN_SFX))}")
            if kind == "MUSIC" and not find_by_stem("music", arg, AUDIO_EXTS):
                sys.exit(f"SCRIPT PROBLEM on line {n}: music '{arg}' is not in the music/ folder")
            if kind == "PAUSE":
                try:
                    arg = float(arg)
                except ValueError:
                    sys.exit(f"SCRIPT PROBLEM on line {n}: [PAUSE: seconds] needs a number, like [PAUSE: 0.5]")
            events.append((kind, arg))
    if not any(k == "LINE" for k, _ in events):
        sys.exit("SCRIPT PROBLEM: the script has no spoken lines.")
    return events


def split_text(text, limit=240):
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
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


def trim_silence(a, thresh=0.02, pad=0.06):
    if a.size == 0:
        return a
    peak = float(np.max(np.abs(a)))
    if peak <= 0:
        return a
    idx = np.where(np.abs(a) > peak * thresh)[0]
    s = max(0, int(idx[0]) - int(pad * SR))
    e = min(len(a), int(idx[-1]) + int(pad * SR))
    return a[s:e]


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: python make_voice.py scripts/ad1.txt")
    script = sys.argv[1]
    name = os.path.splitext(os.path.basename(script))[0]
    outdir = os.path.join("build", name)
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(CACHE, exist_ok=True)

    events = parse_script(script)
    sample = find_sample()
    try:
        exag, cfg = [float(x) for x in os.environ.get("SETTINGS", "0.5:0.5").split(",")[0].split(":")]
    except ValueError:
        sys.exit("VOICE FAILED: settings must look like 0.5:0.5")
    with open(sample, "rb") as f:
        sample_hash = hashlib.sha1(f.read()).hexdigest()
    print(f"Script: {script}\nVoice sample: {sample}\nSettings: expressive {exag:g}, pace {cfg:g}\n")

    state = {"model": None}

    def get_model():
        if state["model"] is None:
            import torch
            real_load = torch.load
            torch.load = lambda *a, **k: real_load(*a, **{**k, "map_location": torch.device("cpu")})
            from chatterbox.tts import ChatterboxTTS
            ref = os.path.join("build", "reference.wav")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", sample, "-t", "20", "-ac", "1", "-af",
                            "highpass=f=70,loudnorm=I=-20:TP=-2:LRA=11,aresample=24000", ref], check=True)
            m = ChatterboxTTS.from_pretrained(device="cpu")
            if m.sr != SR:
                sys.exit(f"VOICE FAILED: model sample rate is {m.sr}, expected {SR}")
            m.prepare_conditionals(ref, exaggeration=exag)
            state["model"] = m
            state["torch"] = torch
        return state["model"]

    def speak(text):
        key = hashlib.sha1(f"{sample_hash}|{exag}|{cfg}|{SEED}|{text}".encode("utf-8")).hexdigest()[:16]
        cached = os.path.join(CACHE, key + ".wav")
        if os.path.isfile(cached):
            print(f"  reused : {text[:60]}")
            return sf.read(cached, dtype="float32")[0]
        model = get_model()
        state["torch"].manual_seed(SEED)
        parts = []
        for piece in split_text(text):
            wav = model.generate(piece, exaggeration=exag, cfg_weight=cfg)
            parts.append(wav.squeeze(0).detach().cpu().numpy().astype(np.float32))
            parts.append(np.zeros(int(SR * 0.2), dtype=np.float32))
        audio = trim_silence(np.concatenate(parts[:-1]))
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak > 0:
            audio = (audio / peak * 0.9).astype(np.float32)
        sf.write(cached, audio, SR)
        print(f"  spoken : {text[:60]}")
        return audio

    voice, lines, shows, sfx = [], [], [], []
    music, pending, open_show, samples = None, [], None, 0

    def now():
        return samples / SR

    def add_silence(sec):
        nonlocal samples
        n = int(sec * SR)
        voice.append(np.zeros(n, dtype=np.float32))
        samples += n

    def apply(markers, at):
        nonlocal open_show
        for kind, arg in markers:
            if kind in ("SHOW", "HIDE") and open_show:
                open_show["end"] = round(at, 3)
                open_show = None
            if kind == "SHOW":
                open_show = {"file": arg, "start": round(at, 3), "end": None}
                shows.append(open_show)
            elif kind == "SFX":
                sfx.append({"file": arg, "t": round(at, 3)})

    for kind, arg in events:
        if kind == "LINE":
            audio = speak(arg.replace("*", ""))
            start = now()
            apply(pending, start)
            pending = []
            voice.append(audio)
            samples += len(audio)
            lines.append({"text": arg.replace("*", ""), "caption": arg, "start": round(start, 3), "end": round(now(), 3)})
            add_silence(GAP)
        elif kind == "PAUSE":
            add_silence(arg)
        elif kind == "MUSIC":
            music = music or arg
        else:
            pending.append((kind, arg))

    end = lines[-1]["end"]
    apply(pending, end)
    if open_show:
        open_show["end"] = end

    sf.write(os.path.join(outdir, "voice.wav"), np.concatenate(voice), SR)
    with open(os.path.join(outdir, "timeline.json"), "w", encoding="utf-8") as f:
        json.dump({"name": name, "duration": end, "lines": lines, "show": shows, "sfx": sfx, "music": music},
                  f, indent=2)
    print(f"\nVOICE DONE: {len(lines)} lines, {end:.1f}s, {len(shows)} media, {len(sfx)} sound effects")


main()
