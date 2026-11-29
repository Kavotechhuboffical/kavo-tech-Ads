"""Builds the ad video from build/<name>/voice.wav and build/<name>/timeline.json (made by make_voice.py).
Layout: plain background, your media (image or short video) in the middle when called,
big captions, sound effects at the marked moments, optional background music that dips under the voice."""
import glob
import json
import os
import subprocess
import sys

# ---------- Look and feel: change these ----------
W, H, FPS = 1080, 1920, 30
BG_COLOR = "0x0B1220"          # background colour
BOX_W, BOX_H = 1000, 1250      # the media is fitted inside this box (phone screenshots are tall)
BOX_CENTER_Y = 840             # vertical centre of the media box
LOGO_WIDTH, LOGO_TOP = 120, 80
SHOW_TOP_LOGO = False          # the logo is already on the end card, so no logo on top of the other scenes
CAPTION_FONT = "DejaVu Sans"
CAPTION_SIZE = 72
CAPTION_MAX_WORDS, CAPTION_MAX_CHARS = 4, 18
CAPTION_LOW_MARGIN = 300       # how far from the bottom captions sit while media is on screen
SFX_VOLUME = 0.55
HERO_SIZE = 96                # words wrapped in **double stars** are shown extra big (the money moment)
# A teal frame drawn around part of a screen so the viewer knows where to look: file -> (left, top, right, bottom) in the picture's own pixels
# Slow zoom on a screen while it is held: file -> end size (1.06 = 6% bigger). Subtle on purpose.
ZOOMS = {"sell-amount.png": 1.06}
HIGHLIGHTS = {"sell-rates.png": (32, 355, 688, 560)}
VOICE_VOLUME = 0.85            # voice level before the final loudness pass
MUSIC_VOLUME = 0.16            # music is levelled first, then set to about 16 dB under the voice: low but clearly heard
END_TAIL = 0.6                 # seconds after the last word (an end card stays on screen through this)
# --------------------------------------------------

AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac", ".opus")
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".m4v")

# Simple built-in sounds so the first video works with no downloads. Put your own files in sfx/
# with the same name (for example sfx/whoosh.mp3) and yours is used instead.
BUILTIN_SFX = {
    "whoosh": "anoisesrc=d=0.9:c=pink:a=0.7,highpass=f=250,lowpass=f=4000,afade=t=in:d=0.45,afade=t=out:st=0.45:d=0.45",
    "boom": "aevalsrc='0.9*sin(2*PI*(45*t+130*(1-exp(-9*t))/9))*exp(-2.5*t)':d=1.6:s=48000",
    "ding": "sine=f=1318:d=1.3,afade=t=out:st=0.02:d=1.28",
    "pop": "sine=f=620:d=0.14,afade=t=out:st=0.01:d=0.13",
    "tick": "sine=f=1900:d=0.05,afade=t=out:st=0.004:d=0.046",
    "riser": "anoisesrc=d=2.5:c=white:a=0.5,highpass=f=400,lowpass=f=5000,afade=t=in:d=2.4,afade=t=out:st=2.4:d=0.1",
}


def is_full(name):
    """Files whose name starts with end (for example end-card.png) fill the whole screen."""
    return os.path.basename(name).lower().startswith("end")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("COMMAND FAILED:", " ".join(cmd))
        print(r.stderr[-3000:])
        sys.exit("RENDER FAILED")


def find_by_stem(folder, name, exts):
    """name can be 'whoosh' or 'whoosh.mp3'. Returns the file path or None."""
    direct = os.path.join(folder, name)
    if os.path.isfile(direct):
        return direct
    stem = os.path.splitext(name)[0].lower()
    for p in sorted(glob.glob(os.path.join(folder, "*"))):
        base, ext = os.path.splitext(os.path.basename(p))
        if base.lower() == stem and ext.lower() in exts:
            return p
    return None


def resolve_sfx(name, outdir):
    found = find_by_stem("sfx", name, AUDIO_EXTS)
    if found:
        return found
    key = os.path.splitext(name)[0].lower()
    if key in BUILTIN_SFX:
        path = os.path.join(outdir, f"builtin_{key}.wav")
        if not os.path.isfile(path):
            run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", BUILTIN_SFX[key], "-ar", "48000", path])
        return path
    sys.exit(f"RENDER FAILED: sound effect '{name}' not found. Add it to sfx/ or use one of: {', '.join(BUILTIN_SFX)}")


def image_size(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def zoom_filter(path, start, span):
    """Slow, gentle zoom while a screen is held (see ZOOMS). Empty text when the screen has none."""
    z = ZOOMS.get(os.path.basename(path).lower())
    if not z:
        return ""
    f = f"(1+{z - 1}*clip((t-{start}-0.4)/{max(0.5, span - 0.4)},0,1))"
    return f",scale=w='trunc(iw*{f}/2)*2':h='trunc(ih*{f}/2)*2':eval=frame"


def ass_time(t):
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


HIGHLIGHT = r"{\c&H00BFD021&}"   # teal for words wrapped in *stars* in the script
NORMAL = r"{\c&H00FFFFFF&}"


def make_chunks(text):
    """Split a line into short caption chunks. *star* words are teal; **double-star** words are teal and big, stacked on top of each other as one phrase. Returns lists of (word, level)."""
    words, level = [], 0
    for tok in text.split():
        if tok.startswith("**"):
            level = 2
        elif tok.startswith("*"):
            level = 1
        word = tok.replace("*", "").strip('.,;:"\u201c\u201d').upper()
        if word:
            words.append((word, level))
        if "*" in tok.lstrip("*"):
            level = 0
    chunks, cur = [], []
    for w, h in words:
        if cur and ((h == 2) != (cur[-1][1] == 2) or len(cur) >= CAPTION_MAX_WORDS or len(" ".join(x for x, _ in cur) + " " + w) > CAPTION_MAX_CHARS):
            chunks.append(cur)
            cur = []
        cur.append((w, h))
    if cur:
        chunks.append(cur)
    return chunks


def chunk_text(chunk):
    if all(h == 2 for _, h in chunk):
        return "\\N".join(f"{{\\c&H00BFD021&\\fs{HERO_SIZE}}}{w}" for w, _ in chunk) + f"{{\\c&H00FFFFFF&\\fs{CAPTION_SIZE}}}"
    out = []
    for w, h in chunk:
        if h == 2:
            out.append(f"{{\\c&H00BFD021&\\fs{HERO_SIZE}}}{w}{{\\c&H00FFFFFF&\\fs{CAPTION_SIZE}}}")
        elif h:
            out.append(f"{HIGHLIGHT}{w}{NORMAL}")
        else:
            out.append(w)
    return " ".join(out)


def write_captions(tl, path):
    shows = [(s["start"], s["end"]) for s in tl["show"]]
    full = [(s["start"], 1e9 if s["end"] >= tl["duration"] - 0.01 else s["end"]) for s in tl["show"] if is_full(s["file"])]
    head = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\n\n"
        "[V4+ Styles]\n"
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,"
        "Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
        f"Style: Mid,{CAPTION_FONT},{CAPTION_SIZE},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,5,60,60,0,1\n"
        f"Style: Low,{CAPTION_FONT},{CAPTION_SIZE},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,60,60,{CAPTION_LOW_MARGIN},1\n\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )
    rows = []
    for ln in tl["lines"]:
        chunks = make_chunks(ln.get("caption", ln["text"]))
        total_chars = sum(len(" ".join(w for w, _ in c)) for c in chunks) or 1
        t = ln["start"]
        span = ln["end"] - ln["start"]
        for c in chunks:
            d = span * len(" ".join(w for w, _ in c)) / total_chars
            style = "Low" if any(a <= t < b for a, b in shows) else "Mid"
            if any(a <= t < b for a, b in full):
                t += d
                continue
            pop = "{\\fscx85\\fscy85\\t(0,120,\\fscx100\\fscy100)}"
            rows.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t + d)},{style},,0,0,0,,{pop}{chunk_text(c)}")
            t += d
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(rows) + "\n")


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: python render_video.py scripts/ad1.txt")
    name = os.path.splitext(os.path.basename(sys.argv[1]))[0]
    outdir = os.path.join("build", name)
    with open(os.path.join(outdir, "timeline.json"), encoding="utf-8") as f:
        tl = json.load(f)
    voice = os.path.join(outdir, "voice.wav")
    total = round(tl["duration"] + END_TAIL, 2)

    ass_path = os.path.join(outdir, "captions.ass")
    write_captions(tl, ass_path)

    inputs = ["-f", "lavfi", "-i", f"color=c={BG_COLOR}:s={W}x{H}:r={FPS}:d={total}"]  # input 0: background
    vf, af = [], []
    idx = 1

    # ----- media on screen -----
    cur = "[0:v]"
    full_spans = []
    for i, s in enumerate(tl["show"]):
        path = find_by_stem("media", s["file"], VIDEO_EXTS + (".png", ".jpg", ".jpeg", ".webp", ".gif"))
        if not path:
            sys.exit(f"RENDER FAILED: media file '{s['file']}' not found in media/")
        s_end = total if s["end"] >= tl["duration"] - 0.01 else s["end"]
        span = round(s_end - s["start"], 2)
        if span <= 0.2:
            continue
        if os.path.splitext(path)[1].lower() in VIDEO_EXTS:
            inputs += ["-stream_loop", "-1", "-t", str(span + 0.5), "-i", path]
        else:
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", str(span + 0.5), "-i", path]
        if is_full(s["file"]):
            full_spans.append((s["start"], s_end))
            vf.append(
                f"[{idx}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS},format=rgba,"
                f"fade=t=in:st=0:d=0.3:alpha=1,setpts=PTS-STARTPTS+{s['start']}/TB[m{i}]"
            )
            vf.append(f"{cur}[m{i}]overlay=x=0:y=0:enable='between(t,{s['start']},{s_end})'[v{i}]")
        else:
            vf.append(
                f"[{idx}:v]scale={BOX_W}:{BOX_H}:force_original_aspect_ratio=decrease,setsar=1,fps={FPS},format=rgba,"
                f"fade=t=in:st=0:d=0.3:alpha=1,fade=t=out:st={max(0.0, span - 0.3)}:d=0.3:alpha=1,"
                f"setpts=PTS-STARTPTS+{s['start']}/TB{zoom_filter(path, s['start'], span)}[m{i}]"
            )
            vf.append(
                f"{cur}[m{i}]overlay=x='(W-w)/2':y='{BOX_CENTER_Y}-h/2+40*max(0,1-(t-{s['start']})/0.35)':"
                f"enable='between(t,{s['start']},{s_end})'[v{i}]"
            )
        cur = f"[v{i}]"
        idx += 1
        key = os.path.basename(path).lower()
        if not is_full(s["file"]) and key in HIGHLIGHTS:
            iw, ih = image_size(path)
            sc = min(BOX_W / iw, BOX_H / ih)
            ox, oy = (W - iw * sc) / 2, BOX_CENTER_Y - ih * sc / 2
            x0, y0, x1, y1 = HIGHLIGHTS[key]
            vf.append(
                f"{cur}drawbox=x={ox + x0 * sc:.0f}:y={oy + y0 * sc:.0f}:w={(x1 - x0) * sc:.0f}:h={(y1 - y0) * sc:.0f}:"
                f"color=0x21D0BF@0.95:t=6:enable='between(t,{s['start'] + 0.6},{max(s['start'] + 0.7, s_end - 0.3)})'[h{i}]"
            )
            cur = f"[h{i}]"

    # ----- logo (optional): brand/logo.png, or the first image in brand/ -----
    logo = find_by_stem("brand", "logo", (".png", ".jpg", ".jpeg", ".webp"))
    if not logo:
        pics = sorted(p for p in glob.glob(os.path.join("brand", "*")) if p.lower().endswith((".png", ".jpg", ".jpeg", ".webp")))
        logo = pics[0] if pics else None
    if logo and SHOW_TOP_LOGO:
        inputs += ["-i", logo]
        hide = "+".join(f"between(t,{a},{b})" for a, b in full_spans)
        enable = f":enable='not({hide})'" if hide else ""
        vf.append(f"[{idx}:v]scale={LOGO_WIDTH}:-1,format=rgba[lg]")
        vf.append(f"{cur}[lg]overlay=x='(W-w)/2':y={LOGO_TOP}{enable}[vl]")
        cur = "[vl]"
        idx += 1

    # ----- captions -----
    fontsdir = ":fontsdir=fonts" if os.path.isdir("fonts") else ""
    vf.append(f"{cur}ass={ass_path}{fontsdir},format=yuv420p[vout]")

    # ----- audio -----
    fmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    inputs += ["-i", voice]
    voice_idx = idx
    idx += 1
    mix = []
    music_path = find_by_stem("music", tl["music"], AUDIO_EXTS) if tl.get("music") else None
    if tl.get("music") and not music_path:
        sys.exit(f"RENDER FAILED: music '{tl['music']}' not found in music/")
    if music_path:
        inputs += ["-stream_loop", "-1", "-i", music_path]
        music_idx = idx
        idx += 1
        af.append(f"[{voice_idx}:a]{fmt},loudnorm=I=-16:TP=-1.5:LRA=7,volume={VOICE_VOLUME}[vo]")
        # music: levelled to a known loudness first, then set steady under the voice (no ducking, so it never pumps)
        af.append(
            f"[{music_idx}:a]{fmt},loudnorm=I=-16:TP=-1.5:LRA=7,volume={MUSIC_VOLUME},"
            f"afade=t=in:d=1.5,afade=t=out:st={max(0.0, total - 1.8)}:d=1.8[mus]"
        )
        mix += ["[vo]", "[mus]"]
    else:
        af.append(f"[{voice_idx}:a]{fmt}[vo]")
        mix += ["[vo]"]

    for j, fx in enumerate(tl["sfx"]):
        sfx_path = resolve_sfx(fx["file"], outdir)
        inputs += ["-i", sfx_path]
        ms = int(max(0.0, fx["t"]) * 1000)
        af.append(f"[{idx}:a]{fmt},adelay={ms}|{ms},volume={SFX_VOLUME}[s{j}]")
        mix.append(f"[s{j}]")
        idx += 1

    af.append(
        "".join(mix) + f"amix=inputs={len(mix)}:duration=longest:dropout_transition=0:normalize=0,"
        f"loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,apad=whole_dur={total}[aout]"
    )

    out_mp4 = os.path.join(outdir, f"{name}.mp4")
    cmd = (
        ["ffmpeg", "-y", "-loglevel", "error"] + inputs
        + ["-filter_complex", ";".join(vf + af), "-map", "[vout]", "-map", "[aout]",
           "-t", str(total), "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out_mp4]
    )
    run(cmd)
    print(f"DONE: {out_mp4} ({total}s, {len(tl['show'])} media, {len(tl['sfx'])} sound effects)")


main()
