# kavopay-ads

KavoPay ad videos in a cloned voice. Blank background, captions, voice, and a KavoPay graph shown at the right moment.

## Step 1: voice test (audio only)

1. Put a recording of the voice in `voice/` (see `voice/readme.txt`).
2. Open the Actions tab, pick **Voice Clone Test**, tap **Run workflow**.
3. When it finishes, download **clone-test** from the bottom of the run and listen.
   `00_original_recording.wav` is the original, the others are the cloned versions.

## Folders (more will be added)

- `voice/` recordings of the voices to clone
- `test_script.txt` default text for the voice test
- `voice_test.py` the test script
- `.github/workflows/voice-test.yml` the test workflow
