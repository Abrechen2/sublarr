# Subtitle Studio

New in Sublarr 2.0, Studio lets you create, translate and check subtitles alongside the video. Enable **Settings → Subtitles → Subtitle Studio** and open **Studio** in the sidebar. The regular editor remains available for quick edits.

## Create your first track

1. Open a local SRT or ASS file, or choose a library video and select **New track**.
2. To draft dialogue from speech, select **Transcribe**. Choose the audio track and the spoken language. For Japanese audio, start with Japanese. Check names and add on-screen signs separately.
3. Choose **Translate** to create a second language track. Check the service and destination before sending text. Hosted providers may charge per request.
4. Adjust timing on the waveform. Choose **Export** and save a copy as ASS for positioned signs and styled dialogue, or SRT for plain text. Open the copy in your player to check the result.

## Review a scene

![An English sentence flagged in German subtitles](studio-analysis.png)

1. Select the target track, open **Analysis** and select a reference. Time ranges help identify missing dialogue even when one line became two. Intentional edits, signs and names can also trigger a finding.
2. Jump to the scene and listen. Add a blank cue if a line is missing. For a second opinion, choose a configured reviewer and inspect its suggestion before applying it. Review sends the selected text and nearby dialogue to the chosen service. Check the destination before approving.
3. For a library video, run the optional speech or scene scan. Each processes the whole video. Green marks speech, red shows possible gaps and purple marks cuts. Speech detection looks for voices without producing a transcript. Music can trigger false positives. A failed scan is inconclusive.
4. Check the findings before exporting. Review your copy in a player before replacing anything.

## Check the rest of a season

Open **Check subtitles** in Library or Repair. Select a season, a target and optionally a reference. The check reads external ASS and SRT files sequentially, up to 4 MiB and 20,000 cues per file. It reports incomplete checks separately and leaves the files untouched. You can cancel between files. With Studio enabled, select a finding to open the corresponding scene.

## Performance and model profiles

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
