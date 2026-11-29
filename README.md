# kavopay-ads

KavoPay ad videos in a cloned voice. Plain background, captions, voice, your graphs and short videos, and sound effects.

## Make a video

1. Write the ad in `scripts/ad1.txt` (see the examples inside).
2. Open the Actions tab, pick **Make Ad Video**, tap **Run workflow**.
3. When it finishes, download **ad-video** from the bottom of the run.

## Script markers

Normal lines are spoken. These lines act at the start of the next spoken line:

- `[SHOW: graph1.png]` show a picture or video from `media/`
- `[HIDE]` remove it
- `[SFX: whoosh]` play a sound from `sfx/` (or a built-in one)
- `[PAUSE: 0.5]` wait half a second
- `[MUSIC: filename]` background music from `music/` (put anywhere)

Extras:

- Put *stars* around words in a spoken line to show them in teal in the captions. The stars are not spoken.
- A media file whose name starts with `end` (for example `end-1.png`) fills the whole screen. Captions are hidden on it.
- Built-in sounds: whoosh, boom, ding, pop, riser, tick. Your own files in `sfx/` with the same name replace them.

## Folders

- `scripts/` the ad scripts
- `media/` graphs, screenshots, short videos
- `sfx/` sound effects
- `music/` background music
- `brand/` logo.png
- `voice/` recording of the voice to clone
- `make_voice.py` speaks the script, `render_video.py` builds the video
- `.github/workflows/make-ad.yml` the video workflow, `voice-test.yml` the voice test
