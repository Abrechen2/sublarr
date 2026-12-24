# Subtitle Studio preview probe

This standalone developer tool checks whether two browsers can display the same short ASS reference scene and play the selected track. It does not expose a server route or enable Studio in the application. It needs a POSIX host, Python 3.11+, FFmpeg with libass, libvpx and libopus, a local DejaVu Sans font, and the project's Playwright environment with Chromium and Firefox.

## Run locally

From the repository root, choose a **new** output directory. The tool creates a five-second Matroska test file with variable frame rate, two audio tones, two overlapping events and a font attachment. It creates a separate WebM per audio track. The output contains your supplied font and any supplied speech. Keep it local.

```bash
cd backend
python -m scripts.studio_probe /tmp/studio-tones --font /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
cd ../frontend
node scripts/studio-probe.mjs /tmp/studio-tones
```

The browser check decodes each tone, checks the expected caption regions before, during and after the overlap, then seeks backwards. STUDIO_CHROMIUM and STUDIO_FIREFOX optionally select local browser executables. The images are rendered on the server side and embedded in these reference clips. This verifies a fallback for styled preview. It does not prove that native browser subtitle rendering supports every ASS effect.

## Optional speech test

Use a separate empty destination and a short local WAV containing speech. The second tone is replaced with this recording, so the two-tone browser check only applies to the first run. In a separate Python environment with faster-whisper installed and an existing local model, run from backend:

```bash
HF_HUB_OFFLINE=1 python -m scripts.studio_probe /tmp/studio-speech \
  --font /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf \
  --speech /path/to/short.wav --language en --model /path/to/local-model
```

The result must contain an in-memory draft. The media directory must remain unchanged during transcription. The times in this draft are relative to the selected window. No translation, download history, billing or app queue is involved. The test checks presence and isolation, not linguistic accuracy. The tested combination was faster-whisper 1.2.1 with PyAV 16.1.0. PyAV 19.1.0 failed during audio decoding with that faster-whisper version.

## Interpreting cost

| Five-second 640×360 scene | Median wall time for one preview | Range across six renders |
| --- | ---: | ---: |
| x86-64 server, two CPU quota, 512 MiB container, FFmpeg 7.1.6 | 180 ms | 175–189 ms |
| Raspberry Pi 3 Model B+, ARM64, low priority, FFmpeg 9.0.2 | 2,047 ms | 1,937–2,952 ms |

Each row covers three runs of two tracks including FFmpeg startup. Different builds and clock rates affect the comparison. The first low-power run was the slowest. These times exclude networking, transcription and translation. Do not extrapolate to feature films or high-resolution video. A future UI should estimate expensive work from comparable samples on the actual device and show an unknown estimate until calibrated.

Use only trusted test media. The reference renderer accepts embedded subtitles from the start of a local file, with a ten-second output limit. FFmpeg may still scan the entire subtitle stream. Arbitrary library inputs, seeking by source timestamp, authenticated access, workload isolation and cancellable jobs require separate integration work before exposing this to users.

## Studio in the 2.0 release candidate

In Settings → Subtitles → Studio, choose a performance mode. Automatic prefers Eco
when the container has at most two CPUs or 2 GiB of memory. Eco prefers Tiny.
The modes limit bundled Whisper threads (1/4/8), concurrent translation or
proofreading requests per process (1/2/2), and translation batch sizes (4/8/16).
Provider limits and the Whisper memory check still apply. These controls do not
resize a separate model server or change background automation.

Save a named profile for a configured model provider to use another model ID
with the same credentials and endpoint. Profiles are shared on the instance.
No credentials belong in a profile. Choose the profile when creating a translation.
Open AI proofreading under a proposed line to check it against the original and
adjacent lines. A network model needs separate approval and may charge for each
request. The suggestion is optional, can be undone and does not change the
source. A model can miss errors. Check the context before applying.

Publishing details are hidden until enabled for the current browser.
This option prepares local metadata and does not upload subtitles.

### External subtitle discovery

A local library scan of a synthetic movie on Plex Media Server 1.43.6.11212,
Jellyfin 12.4.0 and Emby 4.10.3.0 found all four sidecars below. All three
reported the expected language, codec and forced flag. The test inspected
stream metadata, not client rendering, default selection or playback.

| Suffix after the video stem | Language | Forced |
| --- | --- | --- |
| .studio.de.srt | German | No |
| .studio.ar.forced.srt | Arabic | Yes |
| .studio.ja.ass | Japanese | No |
| .studio.ru.ass | Russian | No |

A dialogue export can satisfy a matching wanted item after validation. A forced
export must match a forced request. Sign and song tracks are not full dialogue.
A second video named with the .studio suffix makes the files ambiguous.
Move or rename that video before exporting.

## Review a scene in the development build

The following tools are in development after RC7.

1. Select the target track, open **Analysis** and select a reference. Time ranges help identify missing dialogue even when one line became two. Intentional edits, signs and names can also trigger a finding.
2. Jump to the scene and listen. Add a blank cue if a line is missing. For a second opinion, choose a configured reviewer and inspect its suggestion before applying it. Review sends the selected text and nearby dialogue to the chosen service. Check the destination before approving.
3. For a library video, run the optional speech or scene scan. Each processes the whole video. Green marks speech, red shows possible gaps and purple marks cuts. Speech detection looks for voices without producing a transcript. Music can trigger false positives. A failed scan is inconclusive.
4. Check the findings before exporting. Review your copy in a player before replacing anything.

## Check the rest of a season

Open **Check subtitles** in Library or Repair. Select a season, a target and optionally a reference. The check reads external ASS and SRT files sequentially, up to 4 MiB and 20,000 cues per file. It reports incomplete checks separately and leaves the files untouched. You can cancel between files. With Studio enabled, select a finding to open the corresponding scene.
