# Changelog

All notable changes to Sublarr are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.1.1] - 2027-01-02

Repair subtitles saved for the wrong episode, check a single subtitle against the episode synopsis,
and keep every file safe when moving, undoing or restoring subtitles.

### Added

- **The wrong-episode audit moves a subtitle into the empty episode its release names.** When the
  release names exactly one other episode of the same season, that episode's video is in the same
  folder and has no subtitle in the language, "Search again" moves the file there instead of
  trashing it, and searches the episode it left. The move is in the history and can be undone.
- **The language-agreement audit reads the episode synopsis as a witness.** A lone English subtitle
  whose dialogue clearly matches the Sonarr overview of another episode of its season or the season
  before is reported as `synopsis_names_other_episode`. It is a cautious extra hint: it asks for a
  clear lead over the file's own episode, so it misses files the other audits find.

### Fixed

- **The wrong-episode audit no longer reports correct subtitles.** It leaves a file alone that is days
  older than the download whose release names another episode, reads the episode title in the video's
  name, accepts the absolute number of any episode of a multi-episode video, and asks every
  configured Sonarr. When Sonarr does not answer or is not set up, a number that may be absolute is
  shown as unverified. On two real libraries this took the list from 69 files to 3.
- **The wrong-episode audit finds season 1 files saved for a later season.** When Sonarr knows the
  season sizes, `S01E16` beside S02E05 is left alone only if 16 is that episode's absolute number.
- **A replaced subtitle is no longer judged by a download that never wrote it.** When the recorded
  hash differs, the file is skipped. Without a hash, a file that looks newer than its download is
  shown as "unverified", and "Search again" touches it only when you tick it. Every download now
  records the hash of the file it wrote.
- **The duplicate-dialogue audit checks absolute numbering in release names and subtitle headers.**
  When Sonarr rules out an absolute number, the audit flags the copies and highlights the one
  matching episode if every other copy is misplaced. A replaced or unverified file no longer
  gets a vote from its old download.
- **The duplicate-dialogue audit finds the owner of copied dialogue in another subtitle format.**
  A group of `.ass` copies is decided when exactly one `.srt` of another episode holds nearly all
  of its words, so the copies are suggested for removal and the owner stays. Timing is not compared,
  since two releases of one episode never share it.
- **Forced and SDH downloads no longer stand for the full subtitle.** The wrong-episode and the
  duplicate-dialogue audit judge a full track by its own download only.
- **The duplicate-dialogue audit keeps correct copies.** A second file of the same episode or a
  release numbered on from season 1 (`S03E38` for S03E01) no longer counts against a subtitle.
- **"Search again" rescans the series in the Sonarr or Radarr it belongs to**, also when more than
  one is configured.
- **Libraries built from symlinks work again.** A linked video or subtitle is recognised as present,
  so the language is not searched and downloaded over and over. Saving replaces the link, never the
  file behind it.
- **Hindi subtitles are recognised next to names such as `Show.S01E01.1080p.WEB.mkv`.** `.hi.srt`
  was read as a hearing-impaired track in a language "web", or listed as an orphan.
- **Regional and script variants are kept.** An upgrade, a retranslation or the clean-up after a
  download of `zh` or `es` no longer trashes `.zh-hant` or `.es-419` beside it.
- **Synced and machine-translated subtitles are put aside when their video is replaced**, as
  downloads are, if that option is on.
- **Several health findings of one file can be fixed in a row.** A refused fix now says why, and
  series folders linked inside the media folder work.
- **A manual upload replaces every spelling of the language** (`.de`, `.ger`) in one step, and can be
  undone in the activity log.
- **Moving, undoing, trashing and restoring subtitles never loses a file that changed meanwhile.**
  The file is set aside first, checked, and only then moved or replaced, also on shares without hard
  links. A move that a crash or restart interrupts is finished or taken back on the next start,
  within a quarter of an hour when the container was recreated. A file another program saved at the
  target is never removed. Recovery also waits for a share that is mounted later than the app starts.
  A replacement does not happen when its backup fails.
- **Every file is listed in the trash before it moves there**, so a full disk or a restart in the
  middle of a large clean-up leaves nothing unlisted. After a partial restore only the files still
  in the trash stay listed.
- **Undoing several changes in a row works.** An older version is removed only after the new change
  is recorded, and a failed undo no longer costs one.
- **Undo is refused when the video was renamed**, instead of putting the subtitle where no video is
  and losing it to the next scan.
- **Delete and blacklist blocks only what was really deleted**, handles forced and hearing-impaired
  files, and says when nothing could be blocked.
- **Failed restores and deletes are shown as errors**, and the trash shows the right language for
  forced and hearing-impaired files.
- **Translating a chosen subtitle keeps its kind.** `.en.forced.srt` becomes `.de.forced.srt`, the
  same for hearing-impaired tracks. An existing file of that kind is not overwritten unless forced.
- **The language check no longer calls correct Portuguese, Spanish or Italian subtitles English.** It
  judges only German and English, and reads only the dialogue of ASS files.
- **Advanced sync and adjust timing refuse a shift that would lose whole lines** and change nothing.
  The sync preview lists those lines and shows times again.
- **An unreachable Sonarr or Radarr is reported as such** instead of "not found" in series, search,
  upload, tracks and health scan, and a series-wide delete no longer reports "nothing to delete".
- **The episode list shows every subtitle file of a target language**, including other formats and
  forced or hearing-impaired files, so a bulk delete never takes a file you cannot see.
- **The health sweep, the health status and bulk sync cover all Sonarr and Radarr instances.** One
  that is down does not stop the others.
- **Existing subtitles keep their place.** Repair recognizes language aliases, regional tags,
  modifiers such as SDH and mixed-case extensions. A move requires one matching video of the
  same series and an empty destination. Restored subtitles survive subsequent scans.
- **Undo checks the actual subtitle and its backup.** Changing the bytes while keeping the size
  and modification time now stops undo. Older activity entries without enough evidence can no
  longer replace an existing file. Older remux backups without a recorded file revision require
  manual recovery.
- **More accurate repair results.** An old resync no longer hides a newer replacement. The
  synopsis check judges two editions of one episode separately.
- **Undoing a wrong-episode move shows its own confirmation.** The history showed raw text keys
  instead of a question and button for a moved subtitle, and the repair panel still said every file
  goes to the trash; both now describe the move (EN and DE).
- **A page loaded during a database restore says so and loads its data again afterwards.** It used
  to keep showing empty values until the next manual reload.
- **A synopsis finding of the language-agreement audit says which episode the subtitle reads
  like.** Its row showed "Compared with" and no file; it now names the episode and both scores.
- **A season pack without the wanted episode is no longer logged as an error.** It is a skip and no
  longer counts against the provider.
- **The foreign-track cleanup no longer deletes videos whose name starts with `tmp`.** It took every
  video older than a day with a name such as `tmp_2024.mkv` for a leftover of its own and deleted it
  for good. It now deletes only files that carry Sublarr's own hidden prefix, and it finds its real
  leftovers again, which it had missed since they got that prefix.
- **A wrong-episode subtitle that stays is not blocked.** When the undo entry of a move could not be
  saved, the file stayed in place but was already marked as wrong, so the next scan moved it to the
  trash. It is now blocked only once the undo is saved.
- **A move interrupted by a crash recovers in more cases.** A subtitle comes back when its empty target
  folder is gone, another file of the same name in an unmounted folder no longer ends the recovery,
  and old quality scores go when the moved subtitle was overwritten before the restart.
- **A machine translation is no longer replaced by an original below the minimum score.** When the best
  result could not be downloaded, the next one was installed without checking its score.
- **Screen readers name settings switches and lists by their visible label.** The language picker also
  no longer shows an English prompt in the German interface.
- **The configuration ZIP keeps every detail of a glossary entry.** Target language, term type,
  confidence and approval were missing from the export, so after an import a term for one language
  applied to all of them and an unreviewed suggestion counted as approved. Entries without a series
  are imported as global ones, and invalid entries are skipped.
- **The first start on an empty PostgreSQL database works again.** Since 2.1.0 the app exited once
  before its tables existed and only came up when the container was started a second time.

## [2.1.0] - 2026-12-30

Timing checks and a sync preview in Studio, speech recognition as a fallback for missing subtitles,
and a Bazarr import that takes over profiles and blocked subtitles.

### Added

- **Sync review in Studio.** Corrections are previewed before anything is written, with scene
  checkpoints, before-and-after playback and an optional local speech check.
- **Speech recognition for missing sources.** When no subtitle source exists, the translation queue
  can transcribe the audio with a local engine or Subgen. Off by default.
- **Bazarr import from a backup.** A native backup ZIP brings language profiles, their assignment to
  series and movies, and blocked subtitles, shown in a preview and saved in one step.

### Changed

- **Sync is more careful.** Timing is verified across scenes, clock changes and ambiguous cuts are
  not applied, and the exact version from before a sync is kept.
- **The auto-sync help text says what else auto-sync may do:** correct the timing from the
  embedded dialogue tracks when a sync result is rejected.

### Removed

- **The old `ollama_model` setting.** The translation backend never read it, so changing it had no
  effect. The model is set in the Ollama backend settings (`/backends/ollama/config`);
  `PUT /config` now refuses the old key.

### Fixed

- **A full-backup restore keeps your settings as they were saved.** It no longer writes every
  setting, including those from environment variables, into the database on top of the restored one.
  Without a database in the backup, only settings that differ are imported. An unknown backup name
  now answers "not found".
- **A restore no longer breaks the open page.** Reloading during a restore shows the app, and the
  restore waits a few seconds for running requests instead of refusing at once.
- **One over-long line no longer discards a whole transcript.** In the automatic speech recognition
  fallback, a single stretched line is now shortened to ten seconds and the rest is kept.
- **Approving an original now postpones it when its provider is only temporarily unavailable** (rate limit, budget, circuit breaker) instead of keeping it as not found; rate limits on follow-up requests are no longer read as empty results.
- **A long translation no longer counts as a failed job run.** When one file takes longer than the
  translation job may run, the job now stops itself in time, puts the file back without spending an
  attempt and continues it on the next run. Before, the scheduler cut it off and recorded a timeout.
- **Sync no longer moves a whole file when only a part of it is off.** Before a shift is applied, the
  speech in the video is now checked part by part; if a long stretch clearly fits at another offset,
  the file is left alone and marked for timing review. This catches most cuts in the middle of an
  episode, not every short one near the end.
- **Speech recognition as a fallback works when the audio is not in the subtitle source language**,
  for example Japanese audio with English as source language. The spoken language now follows the
  dialogue track.
- **Manual transcription uses the same line splitting as the automatic one** with the local engine,
  so a line no longer stays on screen across long pauses.
- **A "ForcedNarrative" track is no longer used as translation source** or saved as the full
  subtitle. Forced tracks are skipped when a source is picked, and the full track of a language is
  extracted first.
- **The pending originals dialog names an episode once** instead of repeating the number.
- **One line the translation model cannot deliver no longer fails the whole episode.** A one-line
  answer split over several rows is joined; if a line still has no usable answer it keeps its source
  text and the file is reported as partly translated. A file that would keep more than a few lines
  (or a tenth of them) still fails.
- **The "honorifics" track tagged `enm` is no longer extracted** only to be moved to the trash.
- **The Shoko connection test says when the account is not an admin.** Such an account can look up
  files, but Shoko refuses its rescans and folder scans, and the test still reported success.
- **The health check looks for the Ollama model you saved.** It could not read the setting and
  reported the default model as missing.

### Upgrade notes

- Migration `om1_remove_ollama_model` rewrites stored settings: a saved `ollama_model` becomes the
  Ollama backend's model if that has none, then the old entry is deleted. Old backups that carry it
  are imported the same way.

## [2.0.2] - 2026-12-27

A maintenance release: translation of episodes with a signs-only subtitle, a fast Studio library,
a fully German interface and compose files that start again.

### Changed

- **No default plugin registry.** The preset address no longer existed; the plugin list is now empty
  instead of showing a load error.

### Fixed

- **The Studio library list opens fast.** The Sonarr/Radarr listing is now kept in memory (fresh for
  30 s, refreshed in the background, warmed at startup), so `GET /library` no longer waits 1.7 s on
  Sonarr for 1700 series every time. A failed refresh drops the cached list instead of serving it as
  current; `?refresh=1` bypasses the cache.
- **The shipped compose files start again.** They dropped the capabilities needed to switch to the
  runtime user, so the container restarted in a loop. With a `PUID`/`PGID` other than the default,
  the read-only filesystem no longer stops the start either.
- **The German interface is German.** Buttons, hints, messages, search results, language names and
  the labels the server sends (scoring rules and presets, events, processing steps, provider and
  backend settings) no longer show in English. "Scoring" is now "Bewertung", "Common Fixes"
  "Häufige Korrekturen" and "Health-Check" "Qualitätsprüfung". Tests keep new English texts out.
- **Settings pages fit a phone screen.** Explanation popovers, the duplicate scanner, the Bazarr path
  field and the transcription badges no longer run off the edge or collapse.
- **A signs track no longer hides the full subtitle beside it.** When the sidecar picked as
  translation source holds only signs, every other sidecar of that language is tried, whatever its
  tag or format (`.eng.ass` beside `.en.srt`). Before, only the SRT with the identical name was. On upgrade, translations that had failed this
  way are queued once more.
- **Standalone Library posters for NFO-backed titles.** Series and movies whose `tvshow.nfo` / `movie.nfo`
  already carries TMDB/TVDB IDs no longer show a placeholder when there is no poster image next to the
  NFO (for example Jellyfin/Kodi libraries that keep artwork in their own metadata folder). The scanner
  now fetches the poster from those IDs on the next scan while still skipping the full metadata lookup. A poster that no provider has is looked up again
  after a day, not on every scan.
- **Series metadata refresh uses the configured API keys.** `POST /api/v1/standalone/series/<id>/refresh-metadata`
  built its resolver without the saved TMDB/TVDB keys, so it could not fetch provider metadata and could
  clear a series' IDs. It now passes the configured keys, as the scanner already does.

## [2.0.1] - 2026-12-25

A maintenance release: login handling, the search for missing dialogue, protection for files while
they are being rewritten, and less load on large libraries and small hardware. The database is
migrated on first start.

### Security

- **An old password no longer comes back with the login switch.** Switching login off now asks for
  the current password and deletes it. Switching it on asks for a new one, entered twice, and keeps
  the browser that set it signed in. Before, the switch reused whatever had been set earlier and
  showed the login screen at once. `POST /api/v1/auth/toggle` now needs `new_password` when it
  switches login on and `password` when it switches login off.

### Fixed

- **Missing dialogue is searched for again.** When a local subtitle holds only signs or songs, the
  search keeps the title, season, episode, provider profile and external IDs, and the translator
  checks ASS and SRT candidates from one search per source language. An unchanged signs-only file no
  longer blocks the regular provider search. On upgrade, matching failed Wanted items get an earlier
  search slot, spread over twelve hours. Existing media and subtitle files are not touched.
- **Track removal checks the video again.** A video replaced while Sublarr was working on it is left
  alone and excluded from the following automatic cleanup, instead of losing the wrong track.
- **Sign removal keeps the container.** Repairing an MP4 no longer changes its format, and backups
  keep their permissions. A full backup volume no longer leaves partial files behind.
- **Automation retries** and workers that finish late no longer overwrite the current task or a
  replaced file.
- **Scheduled automation** considers the next run and the time already spent per file before it
  claims more work. A single long job can still finish after the next tick.
- **Translation search** keeps bracketed movie titles and strips only the language labels added by
  the scanner.
- **Repair actions** match what their preview showed and report jobs that did not finish, on desktop
  and phones.
- **Invalid Wanted batch scopes** are rejected, and a batch that fails to start no longer blocks the
  next one.
- **Detailed health** no longer reports a translation backend error when translation is switched off.
- **Subtitle Studio:** navigation stays responsive, overlapping-dialogue checks, episode selection
  and scan cancellation work, and the export button stays readable while its panel is open.

### Changed

- **Less load on large libraries.** Scanner work and batch probes are bounded, and the activity,
  scheduler and recent-job views read the database in fewer, indexed queries. The activity view says
  so when only part of it could be loaded.

## [2.0.0] - 2026-12-24

Sublarr 2.0 adds Subtitle Studio, scoped AI access through MCP and a choice of translation output
format. It also contains the fixes prepared as 1.24.2, which was not released on its own.

### Added
- **Subtitle Studio** (optional, off by default: *Settings → Subtitles → Subtitle Studio*) — create
  tracks from a video or an existing SRT or ASS file, transcribe with Whisper, translate into a
  separate track, adjust timing on the waveform and position ASS dialogue on the preview. Projects
  resume where you left them. Export a track or a bundle as ASS or SRT copies beside the video, with
  backup and undo when a Studio file is replaced.
- **Checks for missed translations** — find possible untranslated lines, missing dialogue, mixed
  scripts, speech gaps and scene cuts, jump straight to the scene and check a whole season from
  Library or Repair without changing files. An AI review cannot approve an untranslated copy.
- **AI access via MCP** (*Settings → System → AI access via MCP*) — each AI client gets its own
  credential and role. Read and review clients only read; a client that may request repairs can
  propose a restore, and you approve every file replacement in Sublarr.
- **Translation output format** — automatic and manual translations keep the source format
  (default), always write SRT or always write ASS, with an ASS style preview and a switch to keep
  existing styles. SRT drops ASS layout and effects. Existing files change only when translated
  again. (#267)
- **Named model profiles and performance modes** — reuse a provider with another model ID, and limit
  Whisper threads and translation concurrency on small servers.
- A link to Finalarr on the About page.

### Changed
- **The library opens faster** — the library collections load independently and are cached between
  views, and unchanged startup status and activity statistics are no longer fetched repeatedly.
- **Automation counts only new work** — unchanged earlier failures are skipped before the search
  limit is applied.
- **Large subtitle shifts are verified** against the dialogue of the embedded track before a file is
  quarantined or rewritten; clipped lines are kept for review.
- Japanese source language settings are respected, and a repeated download after a cleanup is
  rejected.

### Fixed
- **German ASS was missed when searches ran in parallel** — a provider whose per-second budget was
  spent at that instant was dropped from the search, the remaining provider answered with SRT only,
  and the miss was booked as a failed attempt. A spent per-second window is now waited out. (#92)
- **A stray backslash left a whole ASS line in English** — a lone `\` in a model answer now
  separates words instead of rejecting the line. Long ASS lines are wrapped again after
  translation. (#92)
- **English dialogue in German subtitles** — copied sentences and malformed escapes get a targeted
  retry on Ollama, bypass translation memory and are flagged in Activity if still present.
- **Wanted follows the downloaded format** even when a provider first reports an unknown one. (#267)
- **Jellyfin and Emby refresh** finds episodes by title or folder, and ambiguous Jellyfin, Emby or
  Shoko matches are rejected instead of refreshing the wrong item.
- **Translation jobs no longer stay "running" forever** after a restart with a Redis queue.
- Translation sources that stand in for an embedded track are no longer removed as temporary files.
- Movie cards render correctly, Podnapisi failures are shown, and the update check survives a
  reload.
- Chart tooltips on Statistics sit above the legend. (#91)
- Release highlights are shown only when they match the running version.

### Security
- The Gemini API key is sent in a header instead of the URL, and API keys, URL credentials and the
  MyMemory contact address are removed from stored and displayed translation errors.

### Upgrading to 2.0
- Back up your configuration and database. The new database migrations (`mcp1_connector_access`,
  `mcp2_last_used`, `rc4_download_digests`, `rc6_queue_input`) only add tables and columns and run
  automatically.
- **Translation memory** keeps older entries, but automatic translation starts a new cache per
  series, model configuration, prompt and glossary. A glossary change can cause a whole episode to
  be translated again. Check hosted provider costs before starting a batch.
- Configure the media server path mapping when Sublarr and Jellyfin or Emby use different mount
  points. A targeted refresh requires a matching full path.

## [1.24.1] - 2026-12-18

### Changed
- **The stream sweep removes tracks of other languages directly** — every subtitle track whose
  language is not in your language profile (full, SDH and forced alike) now leaves the container
  without a sidecar being written first, never the last subtitle track. Before, a track only went
  when a sidecar proved to hold the same dialogue, so SDH, forced and many full tracks stayed.
  Sidecars are only written for the languages you keep. The original still goes to the trash as a
  backup and can be undone.
- **Cleanup switches say what is kept** — the sweep, audio cleanup and foreign-track switches, their
  confirmation dialogs and the Repair panel now state that only the languages of your language
  profile (audio: the keep list) stay and everything else is removed, forced and SDH included. The
  stream sweep panel lists the kept languages.

- **Pending originals are easier to read** — each entry shows the machine translation that is in use
  now, the original that was found (provider, format, score and how close that is to a perfect
  match), and two clearly named choices: "Install original" and "Keep machine translation", with
  a line above the list on what each does. One click selects all good matches.
- **Bulk approval no longer burns through a rate-limited provider** — installing a pending original
  repeats the search, so once the provider that found it is cooling down the item is postponed
  (and counted as such) instead of failing; it stays pending for the next run. A short pause is
  waited out, so a long batch works through a provider at its own pace.
- **A burst rate limit no longer blacks out a provider for an hour** — when a provider answers
  429 with a retry time of two minutes or less and names no daily reset, it is parked for at most
  10 minutes (capped by the configured throttle). Quota-style limits keep the full throttle.
- **The duplicate-dialogue audit finds which episode a copied subtitle belongs to** — for groups the
  download history cannot decide it now asks cheap extra witnesses: the video's sidecar of another
  language (do both speak at the same moments?), the runtime (dialogue after the video ends is not
  its own) and the ASS header (it often names the episode). Each member lists what the witnesses
  said; a group is decided when one member fits its video and another does not. Nothing is moved or
  deleted without the existing, confirmed requeue.
- **Off, ask or automatic for the duplicate-dialogue check** — a new setting (default off) runs
  the check weekly. "Ask me" prepares proposals you confirm under Repair; "Automatic" also moves
  the files that at least N witnesses call foreign (N = 1 to 5, default 3, none speaking for the
  file) to the restorable subtitle trash, at most 50 per run. Switching to automatic shows the
  usual warning. The wizard overview and the automation settings page list it with that choice.
- **Duplicate video files are told apart from wrong subtitles** — when the videos of a group are
  the same file under several episodes (same size and length), the group is marked as a duplicate
  video, shows no checkboxes and is never flagged, requeued or touched automatically.
- **Repair tools have their own pages** — Repair now looks like the Settings: a second navigation
  lists the tools in groups (subtitles, videos) with the number of findings from the last result and
  a search; each tool has its own address, a short scope description and a language filter (default
  German, "all" possible). The page you are on says which language the result was scanned for, a
  selection is dropped when a new result arrives, a request is sent once even when clicked twice,
  and a failed load is told apart from an empty result.
- **Repair statistics share one view** — the evaluation of repaired, removed and requeued files sits
  on the Statistics page (period, since start, current snapshot, each block with its own error and
  retry state); the health overview uses the same definitions.

### Added
- **Minimum quality for originals** — a language profile can require that a found original reaches a
  share (0–100 %) of a perfect match before it replaces the machine translation, with presets and the
  resulting score for episodes and movies. Weaker finds are left out, so "replace automatically" can be
  used safely.

### Fixed
- Activity → Now shows the title and episode for active searches and translations. It also shows
  the download provider, languages, translation engine, model and line progress when available (#264).
- Auto-sync checks the timing of embedded dialogue before quarantining a downloaded subtitle
  for a large offset. If no embedded text is available, it checks older subtitles in another
  language. A strong match keeps the subtitle in place with its original timing.
- **Repair tools were checked once more at action time** — the duplicate-dialogue requeue rechecks
  the witnesses quorum with a fresh scan, never takes every copy of a group, refuses duplicate videos,
  and stops mid-batch when cancelled; moved files leave the stored result. The stream sweep fails
  with the plan's own error when the second plan cannot be built, and the damaged-subtitle repair
  re-reads the file before writing and treats a missing backup as an error.
- **Release CI** — the player's subtitle cache key is marked as a non-security hash, which the
  security gate of the 1.24.0 build had flagged.

### Upgrade notes
- Schema migration `mq1_min_original_quality` adds a minimum match percentage to language
  profiles. Its default of zero preserves the existing score threshold.

## [1.24.0] - 2026-12-13

### Added
- **Translation source languages are editable** — Settings → Automation → Post-Processing now lists the
  languages Sublarr translates from and searches providers for, in order of preference, so you can add
  Arabic or Russian or drop a language you never want as a source. The list was fixed in the code before.
- **The setup wizard asks about translation** — off by default; if you want it, you choose any
  registered backend (grouped local and cloud, with a note that cloud providers receive the
  subtitle text and may cost money), enter its fields, test it and it becomes the default.
- **The setup wizard ends with a summary** — what was configured and what happens next, with a
  way back to each step.
- **Setup hints** — a blue number on the Settings entry and a list on top of Settings → General
  show required setup that is missing or unreachable and recommended features that are off.
  Recommended hints can be hidden and shown again; none of them switches anything on.
- **The setup wizard shows every automation and switches them on** — the automation step lists
  what Sublarr can do on its own, one line each. Whatever is a single setting has a switch right
  there; anything that deletes or rewrites files asks with its warning first. The last step lists
  what happens next from what you switched on, in the order it runs. The source language offers
  the same list as the target language.
- **Setup hints report problems** — failed scheduled jobs, providers that are not set up or were
  switched off, unreachable media servers, missing watched folders and a database that needs
  attention show up as errors that cannot be hidden. New recommendations: login, extraction,
  automatic repair, dubtitle detection, automatic backup and notifications.
- **Activity shows what runs now and what is scheduled** — the empty Queue and Translations tabs
  are replaced by "Now" (running work with progress, what is waiting, the last finished and
  failed jobs) and "Scheduled" (next and last run of every task).
- **The status bar shows every background run** — repair passes, audits, batches, translations
  and scheduler jobs, with progress where it is known; clicking lists them all
  (`GET /api/v1/system/running`).
- **Remove sign cues from SRT sidecars** — fansub signs ("Item-Box", a place name) that
  were converted into a full SRT sit between the dialogue as cues of their own and stay on
  screen for seconds, hiding the speech. Settings → Subtitle repair has a scan that finds
  candidates (a short label cue without sentence punctuation that overlaps longer dialogue;
  credits, previews and episode cards are left out) and shows the dialogue each one hides.
  A SRT cannot prove a sign, so a candidate is `strong` only with two signals (the text
  repeats, it spans several speech cues, it is a label such as `Name: value`, it is shown long
  and slowly) and `possible` with one. Nothing is ticked by itself; cleaning removes only the
  cues you ticked, and only if the file is byte-for-byte the one the scan read (SHA-256). The
  original is kept as a backup (`.sublarr/backups`, verified equal before anything is written).
  Measured on a 1,700-file anime library: on-screen text such as episode captions, name
  cards and song lines also match, so look at the list before ticking.
  `GET /repair/sign-cues/review` prints the last scan as text (cue, signals, the speech under
  it) so a person or another AI can check what would go. An opt-in automatic mode
  (`sign_cue_auto_clean`, **off**) removes candidates after each scan without
  asking, at most 500 files per run, with the same hash check and backup, and only cues the
  fansub's own ASS (a `.ass` sidecar or an embedded ASS track, in any language) typesets as a
  sign (sign style, `\pos`/`\move`, drawing); an ASS counts only if its timing fits the SRT.
  The same check marks a candidate "ASS confirmed" in the list and demotes one the ASS
  typesets as dialogue;
  `sign_cue_keep_texts` lists cue texts that are never taken for signs. Cues that are an ASS
  vector drawing left as text (`m 0 0 l 144 0 …`, 680 in the 1,700-file sample) are found as
  well; they are no speech and no sign, and are always `strong`.
- **Request timeout for Sonarr and Radarr is a setting** — the 15 s limit was fixed in the
  code, so a Sonarr that needs 16-18 s (large library, NAS, remote access) timed out on
  every call. Settings → Connections → Sonarr has "Timeout for Sonarr and Radarr
  (seconds)" now (`arr_request_timeout`, 1 to 300, default 15, one value for both).
  Reported on Discord.
- **Two Sonarr or two Radarr instances no longer share ids (#69)** — series and movie
  ids are only unique per instance, yet language profiles, per-series/movie settings and
  fansub preferences were keyed by the bare id. They now carry the instance. Existing
  rows belong to the first instance and are not rewritten; the owner of that key is
  pinned, so reordering or removing instances never hands rows to another one. Webhooks
  take the instance from `?instance=` or from the payload's `instanceName` and scan with
  that instance's client. The library page has an instance switch that only appears with
  more than one instance, and Settings show a webhook URL per instance. Single-instance
  installs look and behave as before. The migration also runs on databases Alembic never
  tracked.
- **Targeted search after a provider change (#37)** — when a provider becomes usable,
  the exhausted items it revives query only that provider on their next search, so
  enabling a new one no longer spends another provider's daily quota. A second provider
  enabled before that search joins the target. Setting `wanted_revive_targeted` (on).
- **Probe states on the Wanted page (#3)** — Verified, Analyzing, Could not analyze and
  Unclassified, with counts, a filter and a reason chip. The state is stored, not derived
  at render time; existing rows stay unclassified until their next scan.
- **Old subtitles are set aside when a video is upgraded (opt-in)** — new setting
  `upgrade_quarantine_sidecars`, off by default. When Sonarr or Radarr report that a
  new release replaced the video, the subtitles Sublarr itself saved for the old one
  go to the restorable trash and the languages are searched again; an embedded track
  of the new video counts as present. Sonarr deletes only the sidecars it tracks, so
  the others stayed under the same name and no longer fitted (Horimiya, 2026-12-04).
  Subtitles Sublarr did not write are left alone.
- **Provider ranking** — `GET /api/v1/providers/leaderboard` and a collapsible table
  in the provider settings rank the providers by the downloads that are still the
  newest subtitle of their video, with average score and ASS share.
- **Audit for subtitles that belong to another episode** — `GET/POST
  /api/v1/repair/language-agreement` compares the languages of a video with each other
  and with the video's own embedded track, names the file that does not belong (the
  *culprit*) with its evidence (`wrong_episode_or_content` or `misaligned`) and reports
  nothing it cannot name; ambiguous pairs are only counted as unclear. Constant offsets
  up to ~2.5 s are ignored. The run is a background job with persisted progress; an
  optional text check (off by default) breaks ties by translating the first lines.
  Nothing is preselected, and the requeue (restorable trash, then a new search) needs
  your selection and a confirmation.
- **Audit for identical dialogue in two episodes** — `GET/POST
  /api/v1/repair/duplicate-dialogue` fingerprints the spoken lines of every sidecar and
  finds exact and near-identical copies (MinHash, Jaccard ≥ 0.9), ranked by the release
  they came from or an embedded track as witness. Only the mismatching one is flagged.
  Same background job and same safe requeue as above.
- **Stream sweep (opt-in)** — extracts every embedded text track of a video as a
  sidecar, whether the language is wanted or not, and can then remove the unwanted
  tracks from the container. A track is removed only after its sidecar was verified
  (90–111 % of the lines, ≥ 90 % timing share), never the last one, and the container
  is probed again before the remux. Settings `embedded_sweep_allow_extract` and
  `embedded_sweep_allow_remove`, both off; the default is a dry run with numbers.
  Sidecars it wrote are exempt from the language-filter cleanup, because they may be
  the only copy left.
- **Audio-track cleanup (opt-in)** — takes the audio tracks of languages you do not keep
  out of a video (`audio_cleanup_keep_languages`, default German, English, Japanese,
  Chinese, Korean). A track of an unknown language, one flagged `original` and the last
  audio track always stay, and a video with no track of a kept language is left alone.
  The remux keeps a backup in the trash directory and is verified (exactly these tracks
  gone, video and subtitles unchanged) before it replaces the file. Routes
  `/api/v1/repair/audio-cleanup` (preview, `run`, `status`, `cancel`); the default is a
  dry run, a real run needs `audio_cleanup_allow_remove` (off).
- **The player lists the tracks inside the video** — it offered only sidecar files.
  `GET /api/v1/video/embedded-subtitle` reads one text track out of the container
  (cached per file version, 415 for picture-based tracks); the series page adds them
  to the player's choice with language, title and a forced mark.
- **One library enumerator for the audits** — videos without a wanted row are covered
  too; the audits no longer depend on the wanted list.
- **Database guard at start-up** — SQLite `quick_check` on every boot and a check
  whether the data directory is a persistent mount, in a new `database` block of the
  health answer, with a red banner and a "Back up now" button. The backup is written
  to a temporary file and moved into place, so a failure never leaves half a file.
- **Path-mapping suggestion** — `GET /api/v1/path-mapping/suggest` and a button in the
  path settings propose `remote=local` pairs from the library folders of Emby,
  Jellyfin or Plex, matched by series and movie folder name. The field is filled, you
  still check it.
- **Telemetry you can inspect** — Settings show the exact payload that was last sent
  and the install ID. One list of forbidden fields feeds the builder and a test, so
  paths, titles, URLs, keys, IPs and host names can never join the payload. Telemetry
  stays opt-in.
- **Key pool prompt** — when a provider credential in Settings changes and the pool
  holds exactly one key for it, Sublarr asks whether to replace that key as well.
- **Bazarr defaults preset** — a bundled scoring preset with Bazarr's own weights. The
  bundled presets are now called "Sublarr Anime/TV/Movies" (stored profiles keep
  working: old names resolve). Bazarr's minimum scores and auto-sync thresholds have
  no field in Sublarr and are not part of the preset.
- **Path-route lint (report only)** — `tools/lint_path_routes_use_is_safe_path.py`
  lists routes that read a path from the request without `is_safe_path`.
- **Activity history for everything Sublarr does** — the History tab lists downloads,
  translations, extractions, cleanups, deletions, repairs, syncs and scans, each with the series,
  episode, language, who started it (schedule, automation, webhook, you) and a short summary.
  Filters, search and paging; kept for 365 days by default (Settings → Scheduler).
- **Undo from the history** — "Restore previous version" on rows that have a backup: subtitle
  edits and tool runs, container rewrites, deletes that went to the trash, and repairs. The
  confirm panel names what will be restored and refuses when the file changed since.
- **Versioned subtitle backups** — the original stays untouched in `.sublarr/backups`; each later
  change keeps the state right before it (newest three). Duplicate deletes, cleanup rules, orphan
  deletes and the old target of a retranslation now go to the trash instead of being deleted.
- **Statistics: every action and every scheduled job** — new sections with a tile per action
  category, actions per day, who started them, and per job the runs, failures, duration and the
  last result ("12 found"). The existing charts stay.
- **Activity → Now and Scheduled** — what runs right now and what is waiting, as tables with
  series, episode, task and language; colour pills per kind of action; errors explained in plain
  words with the raw text one click away. Scheduled tasks have an info text each and say what
  "paused" and the interval mean.
- **Settings explain themselves** — an "Example" button next to 18 settings shows a small
  before/after picture; risky switches carry a visible "Risky" badge; the subtitle automation page
  uses the full width, shows the four pipeline steps and calls its master switch what it does
  ("Extract embedded subtitles automatically").

### Fixed
- **Editor and tool backups no longer look like subtitle tracks** — they were written next to the
  video as `<name>.<lang>.bak.<ext>`, which Plex, Emby and Jellyfin read as a subtitle track in
  another language. They now go to `.sublarr/backups`; old backups are still found for restore.
- **"Extract tracks" no longer shows up as a translation** in the job lists.
- **Running the setup wizard again keeps your settings** — it shows the saved values and writes
  only what you change; media servers are kept, and a language profile with its own translation
  backend is named in the summary so you can switch it over (it is never changed on its own).
- **The setup wizard cannot be left by accident** — no sidebar, bars or shortcuts on it; on a
  first run there is no skip and every route leads back until it is finished. Installs with
  Sonarr/Radarr or a completed setup are not affected; a re-run has a Cancel button.
- **Performance profile** — the descriptions state what a profile really sets, a new safety
  margin applies without a restart, a failed save stays on the step, a re-run keeps the saved
  profile, the scheduler dialog no longer reappears afterwards, and hardware detection honours
  container limits (an 8 GB machine now gets the aggressive recommendation).
- **The default translation backend is used without a language profile** — Ollama was used
  regardless.
- **The password is asked once** — after signing in or setting up the password, the app showed
  the login or setup screen a second time.
- **A video replaced during a remux is no longer overwritten** — removing subtitle tracks
  takes minutes, and a Sonarr upgrade landing meanwhile could be replaced by the remux of the
  old release when both had the same track layout. The file's identity is checked right
  before the swap and the remux is dropped when it changed.
- **The language-agreement requeue trashes the file you saw** — each pick now has to carry the
  finding's file, time and size (at most 200 per request, one request at a time).
- **Smaller input checks** — the series batch-delete refuses language/format filters that are
  not lists of strings (an integer answered 500), and the stream sweep refuses to run when no
  media path is configured.
- **See-through tooltips and panels** — 19 components read CSS variables that were never
  defined (`--bg-secondary`, `--bg-card`, `--text-tertiary` …), so e.g. the score
  breakdown in the history table had no background. They use the real tokens, and a test
  fails on any undefined variable.
- **`/api/v1/statistics` answered 500** — the per-series quality query carried a Python
  comment inside its SQL (an older defect, also in 1.23.0).
- **The stream sweep verifies the words, not only the times**, refuses a video that
  changed meanwhile, never trims a file two instances list, and stays inside the media
  path.
- **A stored audit result of an older build** no longer breaks the system settings page.
- **The wrong-episode requeue asks first** — it moved every finding to the trash
  at one click; it now confirms with the count.
- **Undefined theme classes in the UI** — `text-danger`, `bg-bg`, `text-primary` and
  similar names had no style and rendered unstyled; a test now fails on undefined tokens.
- **Redirect parameters are only honoured on the first hop** of a login redirect.
- **Track removal failed on files without per-stream durations** — a WEB-DL whose
  container reports 1524 s for 1440 s of video was refused with "Duration mismatch" although
  nothing was lost (found by running the stream sweep on a real episode). For such files the
  container length gets a wider tolerance (8 %, shorter results only) and the remuxed file must
  keep at least 90 % of the size. The original was never touched; the check still fails closed.
- **Provider search read any file path** — `POST /api/v1/providers/search` handed the
  request's `file_path` to the providers, which hash and probe it. The path is now
  mapped like on every other route and refused with 403 outside the media library.
- **Redirects of GET calls to configured services are checked** — Sonarr, Radarr,
  Emby/Jellyfin, Ollama's health check, LibreTranslate, subgen and the title cache
  follow a redirect only to the same host and port (http to https on the same port, or
  80 to 443, stays possible), so a redirect cannot carry an API key to another service
  or into the network. A target that two URL parsers could read differently
  (backslashes, spaces, credentials in the address) is refused. A service on
  127.0.0.1 still answers its health check.
- **The sparse-sidecar audit of 1.23.0 now moves the file to the trash** — the requeue
  left a sparse file in place, which still counted as the language's subtitle unless
  automatic repair was on, so no replacement was searched. Both audits now move the
  chosen sidecar to the restorable subtitle trash first.
- **Two backups in the same second no longer share a file** — a second backup of the
  same label overwrote the first one's temporary file and, on failure, deleted the
  first backup. Names get a suffix and a failure removes only its own file.
- **The database guard judges the right file** — it checks the SQLite file the engine
  really uses, reports PostgreSQL as having no local volume to judge, counts a tmpfs
  mount as not persistent, and calls a locked file an error, not corruption.

### Docs
- A page "Backing up Sublarr" (named-volume trap, persistence check) and a note in the
  backup settings: Sublarr runs no scheduled backups of its own.

### Upgrade notes
- **Two Sonarr or Radarr instances:** existing language profiles, series/movie settings
  and fansub preferences stay with the first instance (the pinned owner of the default
  key). Nothing is rewritten, so check the second instance's settings once. A renamed
  single instance keeps working; wanted rows stored under the old name are not shown
  until the next scan.
- The migration chain gains `inst1`–`inst3` (instance columns, health findings per
  instance). It also runs on SQLite databases Alembic never tracked.
- The stream sweep and both new audits do nothing on their own: sweeping needs the two
  `embedded_sweep_allow_*` settings, and every requeue needs your selection.

## [1.23.0] - 2026-12-04

### Added
- **Audit for sparse and cut-off subtitles** — `GET /api/v1/repair/sparse-sidecars`
  lists full sidecars of wanted languages that hold almost no dialogue or stop before
  half of the video (prod 2026-12-04: 436 of 16,822, found by script because the
  health sweep had flagged one). `POST /api/v1/repair/sparse-sidecars/requeue`
  searches those episodes again and deletes nothing: the sparse file stays until a
  validated replacement overwrites it. A karaoke-heavy fansub ASS whose dialogue
  counter reads zero is reported as `unclear` and never requeued.
- **Lint rule against stored secrets in responses** — the security-invariants linter
  now fails when a route puts a stored `*api_key*`, `*secret*`, `*password*` or
  `*token*` value into a `jsonify` answer. The four answers that do so on purpose are
  marked as reviewed.

### Fixed
- **Two processes no longer race on a fresh or untracked PostgreSQL database** — app
  and worker both ran `create_all()` at the same moment and the loser died on a
  duplicate type (`sidecar_origins`). The untracked branch now takes the migrations'
  advisory lock first.
- **Redirects from post-processing webhooks are not followed** — the webhook op
  validated only its first URL and then followed redirects to hosts it never saw. It,
  the Discord op and the media-server refresh op (which sends the server token as a
  header) now stop at a redirect, and the webhook op reports it.
- **Subliminal downloads cannot be pointed inside the network** — a provider's API
  answer could name the metadata service or a LAN address as the download link. The
  adapter refuses such a link up front and runs the download inside the connection
  guard of the catalog providers, which also stops a host name that resolves inside
  the network, DNS rebinding and a redirect there. For a host reached through an
  environment proxy the guard stays off (it refuses proxied host names) and only the
  link check applies; a lone NO_PROXY is no proxy. The same fix stops the catalog
  guard from refusing every host name when only NO_PROXY is set.

### Tests
- Scoring invariants over every bundled preset, HI and forced preference and match
  subset: score equals the sum of its breakdown, scoring is deterministic and
  idempotent, ASS never ranks below the identical non-ASS result, and adding a match
  never lowers the score.

## [1.22.1] - 2026-12-04

### Security
- **react-router 7.18.7** — Two high advisories in react-router up to 7.18.4
  (GHSA-2rq8-3rm6-2w8f, GHSA-qhgm-jj2j-75wj). Both target server-side rendering,
  which Sublarr does not use, but the dependency is updated anyway.

### Fixed
- **No download path may trade a subtitle for a signs track** — The check against
  losing dialogue only ran on the SRT→ASS upgrade. A 40-line AnimeTosho signs track
  could still replace a full ASS, a re-downloaded SRT, or become the source of a
  machine translation (prod 2026-10/11: Horimiya, Sword Art Online, Dagashi Kashi).
  `save_subtitle` and the translator's output now refuse any write that keeps under a
  quarter of the dialogue of the existing same-language subtitle, in any format. A
  manual download that would do so fails with the reason instead of overwriting.
- **Upgrade history pointed at the wrong language** — `upgraded_from_id` was the
  latest download of the video in any language; an English upgrade could be chained
  to the German download.

## [1.22.0] - 2026-11-28

### Added
- **Keep Sonarr/Radarr items off the Wanted list** — Settings → Automation →
  Search & Scan (advanced) gains the exclusions Bazarr offers and the TRaSH
  setup guide recommends: Sonarr and Radarr tags (comma-separated, any case),
  Sonarr series types (Standard, Anime, Daily) and "monitored only" for series,
  episodes and movies. Excluded items are skipped by the wanted scan, which
  removes their existing rows when it next visits them (at the latest in the
  next full scan), also when that is most of the library; the webhook pipeline
  skips them too. Everything is off by default.

### Fixed
- **Wanted scans failed after upgrading an older install** — Installs first set
  up before 1.19 run without Alembic tracking, and four columns added since
  (`language_profiles.prefer_signs`/`download_full`,
  `subtitle_downloads.quality_accepted`, `glossary_entries.target_language`)
  were never added to them, so every Sonarr and Radarr wanted scan stopped with
  "column … does not exist". Sublarr now adds every model column such a
  database lacks at startup, and a test catches a forgotten one.
- **TRaSH Guides file names** — Files renamed with the TRaSH naming schemes
  keep their release group after the bracket tokens (`[…][x265]-Group`), anime
  files give their absolute episode (`S01E05 - 005 -`), movie titles keep words
  guessit dropped (`Dune Part Two (2024)`), and Remux counts as Blu-ray source.
- **Provider failures filled the log** — A provider that answers with an HTTP
  error now logs one line instead of a full traceback per search.
- **Advanced settings count** — Search & Scan said "9 advanced settings" while
  it showed more; the count now follows the rows actually shown.
- **Hosted LLMs sent the whole glossary with every batch** (#258) — Claude,
  ChatGPT, Gemini, Mistral and DeepSeek now get only the glossary terms that
  occur in the batch, at most 15, like Ollama already did. That saves input
  tokens on every batch and keeps unrelated terms out of the prompt.
- **Cut-off LLM answers were accepted** (#258) — An answer that stopped at the
  output-token limit could still have the right line count, so its last line,
  ending mid-sentence, was written to the subtitle and the translation memory.
  Sublarr now retries such an answer once with twice the limit and, if it is
  still cut off, translates the batch in halves.
- **Retired default models** (#258) — The Claude Haiku preset used
  `claude-3-haiku-20240307`, which Anthropic shut down, and the Gemini Flash
  preset `gemini-1.5-flash`; they now use `claude-haiku-5-5` and
  `gemini-3.5-flash-lite`. The Gemini backend defaults to `gemini-3.8-flash`
  instead of `gemini-2.5-pro`, which Google deprecated and reroutes from
  December 1, 2026. A model you set yourself is kept. Cost estimates for these
  models and for Claude Haiku 4.5 and Opus 4.7 now use the current prices.

## [1.21.3] - 2026-11-26

### Security
- **The API was open to everyone before the first setup** — Until UI auth was
  set up, every API request went through, so logs, settings and the library
  were readable by anyone who reached the port first. Until the setup is done,
  requests from outside the local network (or through a reverse proxy) now get
  403; the setup itself, `/health`, API-key clients and trusted proxy auth stay
  open. The live connection (log stream, live updates) follows the same rule,
  and with UI auth on it now needs a login even when no API key is set.
- **Catalog providers could reach local files and the LAN** — Optional catalog
  bundles fetched URLs without the download guard: `file://`, loopback, LAN
  and metadata addresses were reachable, including through redirects. Every
  request, redirect and socket of bundle code is now checked. Behind an HTTP
  proxy, catalog requests to host names are refused, because the proxy
  resolves them out of Sublarr's sight.
- **No exception text in API errors** — Error responses no longer carry raw
  exception text (paths, SQL, URLs that may hold API keys); the detail goes to
  the log and the response names a request id.
- **Plugin registry redirects are checked** — The registry fetch re-checks
  every redirect target.
- New CI checks refuse SQL built from strings, shell execution and exception
  text in responses.

### Fixed
- **Standalone mode ignored episode NFOs and season folders** — Files like
  `Season 9/Show - 05.mkv` were parsed from the filename alone and came out
  without a season (listed as E05). The season and episode from an episode
  NFO now win; a missing season comes from `season.nfo`, then the season
  folder name (`Season 9`, `Staffel 3`, `S04`, `Specials`) (#257).
- **A webhook and the wanted search finishing the same item broke the
  request** — Both queued the same auto-sync; the second insert failed and
  left the database session unusable, so deleting the wanted item, restoring
  its status and the notification all failed. The insert is now race-safe,
  and every failed write rolls back before the error is passed on.
- **Wanted search ignored the profile's source language** — The steps that
  download a source subtitle and translate it used the global source language;
  a de→en profile on an en→de install skipped them entirely. They now follow
  the profile, like the rest of the translation path.
- **Remux backups**
  - A second backup in the same second was deleted by the next retention run.
  - Restoring a backup could overwrite an unrelated video with the same file
    name in another folder. Backups now record their original path and restore
    only onto it; backups made before this version show no restore target.
  - Restoring one episode deleted the trashed subtitles of every other episode
    in the folder; now only its own go.
- **An excluded subtitle could still win** — "Exclude"/"only" for HI and
  forced subtitles subtracted 999 points, which a large provider modifier
  could outweigh. Excluded results now always rank below all others.
- **Scoring saves were half-applied on bad values** — Preset import, scoring
  weights and provider modifiers now check value ranges and save all or
  nothing; oversized numbers give a clear 400 instead of a 500.
- **A forced/HI download hid a machine-translated main subtitle**, so the
  search for an original stopped.
- **Library filters** — "Anime" now uses Sonarr's own classification and
  "Low score" the open upgrade candidates, instead of matching almost every
  series and measuring video-file coverage.
- **Editor validation** — Plain text or an empty file showed "Valid (0
  events)"; the warning is now shown.
- **ASS common fixes** — Long-line wrap kept the text but dropped override
  tags and inserted raw line breaks; short-line merge merged overlapping
  events across layers and styles. Both now keep tags, use `\N` and merge
  only consecutive events of the same style.
- **Titrari found nothing useful** — The search sent a field the site ignores,
  so every query returned the site's default list, and like/comment links
  showed up as subtitles. It now uses the site's search form (title only;
  series come as season packs), offers one result per download, sends the
  referer the download needs, takes the requested episode out of a season
  pack and refuses an HTML page instead of saving it as a subtitle.
- **Catalog archives with the same file name in several folders** picked the
  wrong file; the pinned member is matched on its full path.
- Profile source languages must be language codes; "EN" or " de " from an
  older profile is normalised instead of blocking the save.
- **Live updates after signing in** — With UI auth on, the live connection is
  refused until you sign in, and it did not come back afterwards until the
  page was reloaded. It now reconnects at once after login and retries with a
  backoff otherwise.
- **Penalty-rule weights** accepted any number (and `1e400` gave a 500); they
  now use the same -999..999 range as the scoring weights. Oversized numbers
  in other request fields give a 400 instead of a 500.
- Garbled minus signs in four English scoring settings texts.

## [1.21.2] - 2026-11-20

### Fixed
- **Accepting a low-score subtitle did nothing** — The episode Accept button
  ("I'm ok with this quality") only set a wanted entry to ignored, while the
  low-score warning comes from the subtitle's score, so the warning stayed,
  and without a wanted entry the click had no effect at all (#255). The
  decision is now stored with the subtitle: the warning, the low-score
  counters and the upgrade search leave it alone, the score itself is kept,
  and a newer subtitle is judged again.
- **Dashboard Accept and Skip were rejected** — The attention banner sent
  wanted statuses the backend does not know ("accepted", "skipped") and got
  a 400 back. Accept now uses the same stored decision, Skip ignores the
  item, and ignored items no longer appear there as low-score.

## [1.21.1] - 2026-11-18

### Fixed
- **Translations went into German regardless of the language profile** —
  Translate, Re-translate, batch translation and job retry ignored the
  language profile of the series or movie and used the hidden global target
  language, which defaults to German. With a profile targeting another
  language every batch was rejected as "wrong script" (#254). The profile
  governing the file now decides the direction; re-translation replaces the
  subtitle of the item's own language instead of a German one, and the batch
  scan checks each file's own language.
- **Cleanup could trash a profile's source subtitles** — The non-target
  sidecar cleanup and the post-extraction cleanup kept only the global source
  language, so a profile translating from another language (for example
  Japanese) could lose its source tracks and sidecars. Each profile's own
  source language is kept now.

## [1.21.0] - 2026-11-17

### Added
- **Anime glossary suggestions** — The global glossary offers two bundled
  term lists for anime (English → German, 18 terms; German → English,
  11 terms) as a suggestion card. The list can be reviewed before import,
  nothing applies until "Import" is clicked, and terms that already exist
  are kept.
- **Glossary entries per target language** — An entry can name the target
  language it is written for, so a German term list no longer reaches
  translations into other languages. Existing entries keep applying to
  every language.
- **Long lists scroll in their own box** — The trash, the sync run history,
  hooks, standalone folders, the plugin marketplace, the release-group and
  custom scoring lists and both glossaries no longer stretch the page with
  every entry; each scrolls inside a box of capped height. The two trash
  sections fold under their headers, and the glossary suggestion card folds
  away once the glossary has terms.

### Fixed
- **Untranslated batches were saved as translations** — Between two
  Latin-script languages Sublarr could not tell a translation from the
  model echoing its input; one batch came back with ten of fifteen German
  lines unchanged and would have been cached. A batch whose longer lines
  are mostly unchanged is now rejected and translated again. Names, calls
  and short lines don't count.
- **Pending glossary suggestions were applied** — DeepL and Google built
  their glossaries from every entry, and the global glossary path ignored
  the approval flag, so a suggestion nobody had accepted was used anyway.
  Only approved entries reach a backend now.
- **Series glossaries were cut at 30 entries** — The merged series
  glossary silently dropped everything after 30 terms. The limit is gone;
  series terms come first and override global ones with the same source
  term.
- **Grey-on-grey text** — Secondary and muted text (timestamps, help
  texts, metadata) now reach WCAG AA contrast (4.5:1) in both themes.
- **Metadata API keys looked like a missing setting** — TMDB and TVDB keys
  are only read in standalone mode, so the section is now shown only there.
  The TMDB field asked for the v3 API key although Sublarr needs the API Read
  Access Token; the copy now says so.

### Security
- **certifi** pinned to 2026.10.18 or later, which removes the compromised
  emSign root certificates. Dev dependencies with advisories were updated.

## [1.20.3] - 2026-11-16

### Fixed
- **Setup token hidden in the container log** — The log redaction that keeps
  API keys out of the log also masked the one-time setup token, so a new
  install opened from outside the local network showed `***REDACTED***` and
  could not finish the first setup (#252). The token is now printed in full to
  the container console (`docker logs`) only — not to the log file or the
  in-app log viewer, which are readable before the first setup.

## [1.20.2] - 2026-11-08

### Fixed
- **Second-cour releases landed on the wrong episode** — Groups such as
  Erai-raws number a season's second half from 1 again ("Mushoku Tensei II
  Part 2 - 05"). Sublarr read that number as the season's own episode and
  saved episode 17's subtitle for episode 5. The number is now placed by the
  season size (episode 17 of a 24-episode season); when the split can't be
  told, such a release only counts with other proof of the episode.
- **Large remuxes were never translated** — Pulling an embedded subtitle out
  of a video makes ffmpeg read the whole file, and the fixed 120 s limit
  killed it on 7 GB Bluray remuxes whenever the disk was busy. Extraction now
  allows 60 s per GB above the configured limit; timing references, the
  ffsubsync sync and the OCR frame dump scale the same way.
- **AnimeTosho saved Vietnamese, Indonesian and Catalan tracks as English** —
  A track whose language code was missing from the provider's short table
  (`vie`, `ind`, `cat`, …) fell through to a filename guess that defaults to
  English. The track's own tag now decides, for every language.
- **Downloads in the wrong language were saved** — The download check only
  compared writing systems, so Indonesian under `.en` or English under `.de`
  passed. Sublarr now reads the dialogue and refuses a download that is
  plainly another language; short files and languages outside the detector's
  set are not judged.
- **Signs-only tracks were extracted as the full subtitle** — An embedded
  track of title cards and credits (8 lines for a 24-minute episode) was
  written as the full sidecar and the episode counted as subtitled. Such a
  track is now dropped and stays in the container, and the episode is
  searched.
- **A style named "Subtitle" counted as signs** — The signs pattern matched
  "title" inside "Subtitle", so dialogue in that style was left untranslated
  and the file could count as signs only. Short song styles such as
  "OP - Rom" now count as songs.
- **The video length was unknown for many MKV files** — MakeMKV and mkvmerge
  name the length tag `DURATION-eng`, which Sublarr didn't read. Without a
  length, the checks for signs-only files, mismatched lengths and timing were
  skipped for those videos.
- **An embedded English track was never translated after a re-search** — With
  the automation queue on, the scheduled search leaves translation to the
  queue, but an episode whose only source was a track inside the video never
  got there. It waited a month between searches instead. The search now hands
  such episodes to the queue.
- **Song lyrics with a group prefix were translated as dialogue** — Song
  styles like "Neo OP English Top", "Kara-ED-Eng" or "DAL V - OP English"
  were counted as dialogue, so their lyrics went to the translator. The OP/ED
  pairing is now recognised anywhere in a style name, and underscores
  ("OP_Romaji") count as separators when the language check leaves lyrics out.
- **A signs-only subtitle stopped the queued translation for good** — With
  automatic repair on, a German sidecar that holds only a title card and the
  credits keeps the episode wanted, but the queued translation still took it
  for a real subtitle and skipped the episode on every pass. The translation
  now discounts such a sidecar the same way the scan does.

## [1.20.1] - 2026-11-06

### Security
- **Sign-in without a password opened the API from anywhere** — With UI
  authentication turned off, any client could ask for a session without a
  password, and that session opened every API route and handed out the API
  key, although a key was set. Over the plugin installer this reached code
  execution. A password-less session is now only given to clients on the local
  network (loopback, private ranges, Tailscale), never through a reverse proxy
  and never before the first setup, and it ends as soon as UI authentication
  is turned on. Behind a reverse proxy, turn UI authentication on.
- **The first setup could be claimed by anyone** — Until UI authentication is
  set up, the setup now needs the local network or a one-time token that
  Sublarr writes to the container log at start.
- **The API key alone no longer switches sign-in off** — Turning UI
  authentication on or off with the API key now also needs the UI password.
- **Other apps on the same host could act with your session** — A page of
  another app on the same host (another port) could make the browser send
  changes to Sublarr with its sign-in cookie. Changes that rely on the cookie
  are now refused when they come from another origin.
- **Sessions outlived logout and password changes** — Logging out now ends
  that session on the server too, so a copied cookie stops working; changing
  the password or turning UI authentication on or off ends every other
  session. Existing sessions end once with this update; sign in again.
- **Webhooks no longer need the API key** — Sonarr, Radarr and Jellyfin held
  the API key for their webhooks, and that key could install plugins: whoever
  read their settings could run code in Sublarr. Webhooks now have their own
  secret, generated on first start and shown under Settings → System → Hooks,
  which opens the webhooks and nothing else. The API key keeps working on
  webhooks until you turn "Keep accepting the API key on webhooks" off there;
  do that once every connection uses the webhook secret.
- **Plugins install only from the plugin index** — The installer took the
  download URL and hash from the request, so any HTTPS file could be
  installed. URL and hash now come from the plugin index, installing or
  removing a plugin needs a signed-in session (the API key alone is refused),
  plugin names are checked (the name "." removed every installed plugin), and
  each download redirect is checked like the first URL.
- **Sync engine installs are pinned** — "Install alass" downloaded whatever
  the latest GitHub release was and made it executable without checking it,
  and "Install ffsubsync" installed any version. alass is now version 2.0.0
  and only installed when its SHA-256 matches; ffsubsync is pinned to 0.5.1.
  alass 2.0.0 ships a Linux x86-64 binary only; on other systems install it by
  hand.
- **Fonts came from Google** — The interface loaded Inter and JetBrains Mono
  from Google's servers, which sent every visitor's IP address to Google. Both
  fonts now ship with Sublarr, and the Content Security Policy no longer
  allows Google's font hosts.

### Fixed
- **Wanted scans on large libraries never completed** (#248) — A full scan
  that needed longer than the job's two-hour ceiling was stopped, pruned
  nothing and kept its watermark, so every following scan was full again and
  stopped again; rows for moved or deleted files stayed forever. A stopped
  full scan now resumes where it stopped on the next run, and the pass
  finished in parts prunes against everything its parts covered. A stopped
  scan also still removes rows whose file is gone or whose subtitle is
  already there, stops between series instead of fetching and probing the
  rest only to discard it, and releases the scan lock before its final
  report, so a stalled report no longer answers every refresh with 409.
  Thanks @Svnow132 for the detailed report.
- **A Sonarr hiccup could delete a series' wanted items** — When Sonarr did
  not answer the episode list of one series during a full scan, the scan saw
  that series as empty and its cleanup removed all its wanted items (one
  series never trips the cleanup fuse). Its items are now kept.
- **Dubtitle sweep only ever looked at the first 1,600 files** — Every run read
  the same alphabetically first paths, so a larger library was never covered.
  The sweep now continues where the last run stopped.
- **Standalone: a profile read error deleted pending items** — The scan fell
  back to the global language and "no forced subtitles" and dropped the
  pending items of the title's real languages. A title whose profile cannot be
  read is now skipped and logged.
- **Standalone: deleted or moved films stayed in the library** — Films whose
  file is gone are now removed with their wanted items (only under enabled,
  reachable watched folders); a moved film no longer shows up twice.
- **"Already running" until a restart** — The dedup scan, the subtitle repair,
  the wrong-episode requeue and the MT approval batch now release their
  running flag when their background worker cannot be started.
- **Foreign-track sweep never finished on slow storage** — Every run walked
  the library from the start; a walk longer than the job's two hours (a
  Raspberry Pi, a slow network share, a very large library) was stopped every
  time, so the sweep never got past it. A stopped walk now continues where it
  stopped. Files in a folder the walk cannot read keep their cached result
  instead of being treated as deleted.
- **A stopped wanted scan waited for every probe of the current series** —
  Probes not yet started are now dropped when the scan is asked to stop.
- **MT: a profile read error deleted the wanted item** — With "keep seeking
  the original" on, the item was deleted instead of kept provisional when the
  profile could not be read. It is now left alone until the profile reads.
- **Scheduler: a stalled history write blocked the job** — The run-history
  row is now written after the job lock is released.
- **An offline share deleted its library's items** — Cleanups treated every
  file they could not see as deleted: a NAS that dropped, an I/O error or a
  share that was not mounted removed wanted items (up to the fuse), standalone
  series, movies and episode ids, download history and probe cache entries. A
  file now counts as deleted only when the disk vouches for it; unreadable or
  unmounted ones are kept. A full wanted scan also keeps the items of episodes
  it could not read, and standalone cleanups only judge enabled watched
  folders. A disk whose mount folder disappears on unmount (udisks under
  /media, autofs) is treated as off, not deleted.
- **Standalone: a large first folder starved the others** — Folders are now
  scanned least recently scanned first, so a pass the scheduler stops after a
  slow first folder continues with the next one.
- **MT re-seek starved behind pinned items** — Pinned items and items whose
  profile stopped seeking no longer hold the front of every batch.
- **Several Sonarr or Radarr instances** — Profile assignments are keyed by the
  title id, which two instances number independently. While more than one
  instance is configured, the scan no longer drops items for languages "not in
  the profile", since that profile may belong to another instance's title.
- **Windows path mappings ignored case** — `D:\TV` and `d:\tv` now map the same.
- **Lighter on small hardware** — The upgrade scan reads four columns instead
  of whole download rows and commits in batches; a large series' episode ids
  are written in one transaction; the wrong-episode audit loads only the
  newest download per file; the probe-cache cleanup deletes in chunks below
  SQLite's parameter limit.
- **"Keep seeking the original" never sought it for translated ASS** — The
  scan filed an item served by Sublarr's own .ass translation as provisional,
  and the cleanup right after it removed the item because an .ass was there.
  Every full scan added and removed the same items (about 1,600 on a test
  library) and the re-seek never saw them. The cleanup now keeps them. An
  embedded track next to our own .ass no longer sends the item into an
  extraction that never writes beside an .ass.
- **Provenance lookups scanned the whole download history** — The index on
  `subtitle_downloads.file_path` is back (migration), so scans and cleanups
  no longer read the full table once per file.
- **Wanted scans slowed down on libraries with many subtitles** — The check
  for signs-only sidecars keeps a cache of each file's dialogue count. It held
  8,192 files and was emptied whenever it filled, so a library with more
  sidecars than that parsed every file again on every scan (a cleanup pass on
  a test library: 172 s instead of 59 s). The cache now holds 65,536 files and
  drops only its oldest entries when full.
- **Errors no longer vanish silently** — 44 places that caught an error and
  carried on without a trace now write it to the debug log.

## [1.20.0] - 2026-11-03

Sublarr can now find and repair more bad subtitles by itself. Every case
below came from one anime series on a production library, where none of them
was caught. The repairs are opt-in: turn on **Settings → Automation →
Automatic Repair** (marked *opt-in* below); an update leaves your library
alone until you do.

### Added
- **Automatic Repair setting** — One switch, off by default, for the timing
  check on downloads, the timing repair on disk and treating signs-only
  sidecars as missing.
- **Timing check for every download** (opt-in) — Each downloaded subtitle is lined up
  with the video before it is saved: against an embedded text track (MKV and
  MP4 `mov_text`), or else against a full sidecar in another language. A
  subtitle that runs a constant few seconds early or late is shifted into
  place; one whose lines fit the video at no offset (another cut or episode)
  is skipped for the next candidate. A sidecar used as the reference never
  blocks every candidate, since it may be the wrong one itself.
- **Timing repair for subtitles already on disk** (opt-in) — The nightly
  subtitle-health sweep checks the same for existing sidecars. A delayed one
  is shifted (the original is kept as a backup); one for another cut is
  moved to the trash, its download blacklisted and the episode searched
  again. Both act only on a certain verdict and can be undone. The health
  panel lists "Timing offset" and "Timing does not fit the video" either way.
- **Configurable ASS size limit** — The largest ASS/SSA file the sanitizer
  accepts is a setting now (Settings → Format & naming → Embedded
  extraction, 1–50 MiB, default 20 MiB as before). Thanks @KaramTNC (#247).
- **ASS extraction by stream copy** (opt-in) — Embedded ASS/SSA tracks can
  be copied unchanged instead of re-encoded, which is faster and avoids
  stalls on complex tracks; a failed copy falls back to the encoder
  (Subtitle Automation → Auto-Extract Queue). Thanks @KaramTNC (#244).
- **Jimaku: language for unmarked files** — Jimaku files without a language
  marker are still read as Japanese; the provider settings can now skip
  them or read them as English instead. Thanks @KaramTNC (#246).
- **AnimeTosho: torrent-level attachments** — Multi-sub releases carry
  their subtitles on the torrent instead of on its file (torrent 695392:
  40 tracks, German among them, none per file); they are now used when the
  torrent title names the episode. Can be switched off in the AnimeTosho
  provider settings. Thanks @KaramTNC (#245).
- **All switches in the UI** — "Automatic repair" sits in the upgrade rules
  (Settings → Automation → Search, scan & upgrades); the subtitle-health
  check, nightly sweep and auto-fix, configurable only through the API so
  far, have switches on the subtitle-health settings page.

### Fixed
- **Series overrides show what is saved** — The series page's scheduler
  overrides (priority, minimum attempts per day, ASS requirement) always
  opened as "inherit" and 0, so saving one field reset the other two. They
  are now loaded from the server (new `GET /api/v1/series/<id>/settings`),
  and the panel uses the Sublarr design instead of unstyled form controls.
- **Gestdown found nothing** — Its subtitle path takes the language
  ("en"); the provider sent Addic7ed's numeric ids, which the API answers
  with 404 for every language.
- **BetaSeries found nothing** — `/subtitles/show/<id>` and
  `/subtitles/movie` do not exist (404). Episodes are now looked up and
  their subtitles fetched by episode id; BetaSeries has no movie subtitles.
- **Napisy24 reported subtitles it did not have** — The search sent the
  wrong hash, took the API's "no subtitle" answers (OK-0, OK-1, OK-3) for
  hits and built a download address the API does not have. It now follows
  the documented protocol and reads the subtitle from the answer itself.
- **OpenSubtitles follows its API docs** — Episode searches send the series
  as `parent_imdb_id`, VIP accounts use the host their login names, a
  download that uses up the daily quota stops the next ones until the reset
  without another request, and files from trusted sources count as trusted.
- **Jimaku offers the right season and episode** — Jimaku's name search
  returns every season of a series and unrelated titles, and every file of
  every episode: 440 files for one Mushoku Tensei episode, with a season 3
  file ranked first and the right ones without an episode match. Results are
  now limited to the series' entries for the queried season and to files of
  the queried episode, and carry their episode and season match. When the
  full title finds nothing ("Frieren: Beyond Journey's End"), Sonarr's
  alternative titles and the main title are tried. Language tags such as
  `[JPN]`, `[ENG]` and `.ja` are read; files tagged with two languages count
  as unmarked.
- **Key pool dialog** — The "Add key" dialog of the provider settings had no
  styling at all and asked for a tier, user name and password for providers
  that have none. It now uses the Sublarr design and shows those fields for
  OpenSubtitles (and user name/password for LegendasDivx and Turkcealtyazi)
  only. The pool is labelled as an optional addition to the "API Key" field,
  instead of a second "API keys" heading.
- **A passing provider test clears an old failure streak** — Jimaku showed
  "Error, 48 consecutive failures" next to "Test: OK"; the failures were
  searches from before its key was set.
- **Wanted items follow the profile's languages** — When a language is
  removed from a series' or movie's language profile (or the title gets a
  profile with other languages), the next scan removes its waiting wanted
  items for that language instead of searching for them forever. Items with
  a result or history (a provisional machine translation) stay (#234).
- **Manual download of a result that vanished** — When a picked subtitle no
  longer shows up in the fresh search, the provider is asked for it by its
  id; a result rebuilt that way is classified as signs or full by its
  content, so a signs track never settles the full subtitle. Thanks
  @KaramTNC (#243).
- **Slow providers are no longer thrown away** — AnimeTosho needs up to
  30 s for a season-pack search; the search stopped waiting after ~23 s and
  dropped its answer every time. A late answer is now kept for six hours,
  the next search for the same episode uses it, and the episode is searched
  again on the scheduler's next pass.
- **AnimeTosho finds season packs of older seasons** — Without an AniDB
  episode id the search for "Show 05" filled up with the airing season's
  episode 5, so the BD packs of season 1 never showed up. When that search
  finds nothing, the season is asked for next. Release names may also use
  any of Sonarr's alternative titles for the series ("Mushoku Tensei - S01").
- **A signs-only file goes when the real subtitle arrives** (opt-in) — A new full
  `.de.srt` now moves a signs/credits-only `.de.ass` of the same episode to
  the trash, so the player no longer offers both.
- **Signs-only sidecars on disk are searched again** (opt-in) — A full `.de.ass`/`.srt`
  that holds only a title card and credits (10 lines for a 24-minute episode)
  no longer counts as the subtitle: the wanted scans and the search treat it
  as missing, the episode gets its search attempts back, and the file stays
  until a validated replacement overwrites it. The subtitle-health check
  flags the same files (it missed exactly 10 lines) either way; the nightly
  sweep queues a search for them. `.forced` and signs sidecars are never touched.
- **No more doubled language tracks** — A sidecar spelled with an ISO 639-2
  code (`X.deu.srt`) that holds the same subtitle as the `X.de.srt` beside it
  is moved to the sidecar trash by a new "Duplicate language codes" cleanup
  rule, so Emby no longer lists two German tracks. The rule is created
  disabled; enable it under Settings → Cleanup.
  Forced and HI variants only pair with their own kind, different content
  keeps both files, and an alias file without a canonical one stays.
- **Signs tracks no longer pass as full subtitles** — A subtitle with far too
  few dialogue lines for the video is now refused as the full subtitle,
  whatever its style names say (for example 7 sign lines in style "Default"
  for a 24-minute episode). Shorts stay unaffected: the check needs the
  video's length and allows a few lines for a few minutes.
- **Upgrades keep the dialogue** — An SRT→ASS upgrade and the "keep ASS"
  cleanup no longer replace a subtitle with one that holds under a quarter
  of its lines.
- **No translations from signs tracks** — Translation refuses a source that
  holds only signs and tries the next one: the SRT beside it, the provider
  search. `.forced` and `.signs` sidecars are never used as a source.

## [1.19.2] - 2026-11-03

1.19.1 was tagged but never published; its fix ships in this release.

### Fixed
- **English interface showed German pop-ups (#231)** — Toasts, the sync
  dialog, the cleanup settings, the settings help texts and the settings
  search were partly hardcoded in German and stayed German with the
  interface set to English. They now follow the interface language.
- **Embedded subtitle extraction — English text under a German name** — A
  subtitle track whose words are English but whose name says German (or the
  other way round) is no longer adopted or kept. Extraction now reads the
  text of an SRT and drops it when the language is clearly the other one; the
  track stays in the video. Before, only the script was checked, so English
  passed for German and sat in `.de.srt` files unnoticed.

## [1.19.0] - 2026-11-01

A consistency audit (#61) checked that every setting the interface offers is
saved, read back and actually used, and that the same rule is applied
everywhere it matters. This release fixes what it found, and makes signs &
songs subtitles work for anime.

### Added
- **Signs & songs subtitles** — Sublarr now tells signs & songs tracks (only
  signs and lyrics, for watching the dub) apart from full dialogue subtitles
  and other forced ones. AnimeTosho tracks are recognised by their name and
  the forced flag of the original release. The interactive search marks them
  "S&S".
- **Language profile: Prefer signs & songs** — Searches forced subtitles for
  every episode and takes signs & songs before other forced ones. They are
  saved as `.forced` so Jellyfin, Plex and Emby treat them as forced.
- **Language profile: Download full subtitles** — Turn it off to get only
  forced or signs & songs subtitles and no full dialogue subtitle.
- **Minimum score per language** — Settings → Scoring takes a minimum score
  per language (for example German 80, French 70). It applies to the next
  search without a restart.
- **Disk space warning** — An hourly check warns when the config or media
  disk passes the configured percentage: in the log always, as a
  notification when enabled, once per folder per day.
- **Default library view** — The library opens in the view chosen in the
  settings, unless this browser has picked one.

### Changed
- **One set of rules for saving settings** — Saving in the interface and
  importing a backup now check values the same way and store them in one
  step: a single invalid value saves nothing and is named with its reason.
  Lists and numbers keep their type across restarts, and a stored number
  outside its range is moved onto the limit instead of being reset.
- **Titles without a profile use the default profile everywhere** — The
  wanted scan already took their languages from the default profile; the
  search now applies its provider list, scoring preset, HI rule and filters
  as well.
- **Paths that only come from the container** — Port, media path and
  database path are shown read-only and can no longer be changed through
  the interface or a backup; set them as environment variables.
- **Backup export and import** — An export can be imported again as it is.
  It leaves out the container-only paths, keeps secrets masked, and an
  import shows every skipped key with its reason.

### Fixed
- **Signs & songs were taken as full subtitles** — On AnimeTosho a signs
  track scored the same as the dialogue track and could be saved as the
  normal subtitle. The regular search now only takes full subtitles, and a
  downloaded file of nothing but signs is refused for it.
- **Forced subtitles were never searched when subtitles already existed** —
  The forced search only started when the full subtitle was missing, and the
  wanted list dropped it again as soon as the full one appeared. In
  standalone mode it never started at all.
- **Forced search could return full subtitles** — Within five minutes of a
  normal search for the same episode, the forced search was answered from
  its cache, full subtitles included. A perfect full match could also end
  a forced search early.
- **A slow provider was missing from searches for five minutes** — When a
  provider answered after the search timeout (AnimeTosho at times takes 20–30
  seconds), the results without it were cached, and the next searches for
  the same episode, the manual search included, showed nothing from it. The
  same happened after a search stopped early at a perfect match. Only
  searches that heard from every provider are cached now.
- **"Prefer" and "Only" for forced subtitles had no effect** on AnimeTosho,
  Jimaku and SubDL results, because the score was computed before the
  subtitle was recognised as forced.
- **Backups restored language profiles without their languages** — The
  import read different field names than the export writes. Restored
  profiles now keep their languages and options and show up right away.
- **Provider accounts were not used** — Credentials entered for several
  providers were saved under names the providers never read. They now take
  effect as soon as they are saved.
- **Drain-worker switch had no effect** — Turning the extraction and
  translation queue off now stops it from taking new work.
- **Subtitles of the wrong video** — Sidecar files were matched to a video
  by name prefix, so a video could pick up the subtitles of another video
  whose name starts the same way. Matching now uses the exact file name.
- **Empty subtitle files counted as subtitles** — Files with only a header
  (common for extracted ASS tracks) no longer remove an episode from the
  wanted list; UTF-16 subtitles are recognised.
- **New subtitles were not always processed** — Extracted tracks, manual
  extractions and translations now all go through the same post-processing.
- **"Missing" on the dashboard** — The counter showed all wanted items; it
  now counts only those without any subtitle.
- **Path mapping in spell check and video tools** — Four routes used the
  Sonarr/Radarr path without mapping it.
- **Language tags and file names** — The embedded-subtitle provider, the
  file-name parser (`.signs`, full language names, region tags) and the
  cleanup (`.ssa`) use the shared language table.
- **Ollama connection test** — The setup wizard and the settings use the
  same check, which tests the URL and model from the form.
- **"No providers" could not be selected** — Turning off every provider is
  now stored as such instead of falling back to all.
- **Metadata cache lifetime and Gestdown retry delay** — Both settings now
  take effect.
- **Translation sanity check** — The check runs before a translation is
  written, not after.
- **Interface** — Switches stored as text show the right state, the login
  redirect keeps a reverse-proxy prefix, error messages show the server's
  reason, and 15 missing German and English texts were added.
- **Settings page could stop loading** — A number too large for the
  browser (for example 1e999) was accepted and broke the settings page.
  Such values are now refused, and an already stored one is ignored on
  restart.

### Removed
- **Forced subtitle scoring and the global forced preference** — The regular
  search no longer considers forced subtitles, so both settings had nothing
  left to decide. Profiles that used "Only" now have "Download full
  subtitles" off and forced subtitles on; "Prefer" turns forced subtitles on.
- **21 settings that never had an effect** — Download limits, scan filters,
  file-name rules, episode context and auto glossary, auto-sync threshold
  and fallback engine, the old quiet-hours fields (the Quiet Hours table
  stays), default library sort and date format. They were saved but read by
  nothing. Stored values are ignored.

### Security
- **API keys and PINs encrypted at rest** — Keys ending in `_apikey` and
  `_pin` (for example the TVDB PIN) were masked in the interface but stored
  in plain text. They are now encrypted, and existing values are encrypted
  on upgrade.
- **Secrets stay with their address** — Changing a media server's or
  instance's URL while its key was still masked sent the stored key to the
  new address. A masked key is now only kept for the same instance at the
  same address.
- **Backups import only safe keys** — An import could set plugin or
  post-processing settings. It now accepts only regular settings and the
  catalog provider settings.

## [1.18.4] - 2026-10-31

### Fixed
- **Setup wizard could not save** — Every step of the first-run wizard
  failed with "Failed to save settings" since 1.14.0: the wizard sent two
  settings the server does not know, and the default Ollama address
  (localhost) that the server refuses. Nothing entered in the wizard was
  stored, the path mapping included. The wizard now saves only real
  settings, stores the automatic search choice as the wanted-search
  interval, and shows the server's reason when a save is refused.
- **SubsDump searched a private network address by default** — The
  provider came with a LAN address as its default server, so every new
  install spent about 16 seconds per search waiting for a host that does not
  exist. SubsDump now has no default address and stays inactive until you
  enter the URL of your own SubsDump server.
- **Wanted scan says why it finds nothing** — When the files Sonarr or
  Radarr report are not visible inside Sublarr, the scan skipped them
  without a word and the wanted list stayed empty. It now logs a warning per
  series or movie with an example path and points to the /media mount and
  the path mapping.

### Security
- **follow-redirects 1.16.2** — The HTTP library behind the web interface's
  API calls is updated for GHSA-mrwp-f3q8-3g9p (credentials could follow a
  redirect to another host).

## [1.18.3] - 2026-10-30

### Fixed
- **Sync of subtitles made for another cut of the episode** — A subtitle
  taken from another release often has a few seconds more or less after the
  opening or at the eyecatch. ffsubsync answered such a file with a small
  framerate change (1000/1001), Sublarr rejected that, and the subtitle
  stayed seconds out of step. Sync now finds those cuts in the dialogue
  pauses and shifts each stretch on its own; openings and signs move with
  the stretch they belong to. The plan has to agree with ffsubsync's own
  measurement and clearly beat chance, or the file is left as it was. A
  25/24 speed difference is not touched. Applies to automatic sync, manual
  sync and the sync preview.
- **Hearing-impaired markers in other languages** — HI removal now also
  removes markers such as "[HERMES stöhnt]", "[Gelächter]" or "(seufzt)":
  short bracketed text without sentence punctuation, in any case and with
  umlauts, and speaker labels with umlauts. Bracketed sentences such as
  "(I love you.)" stay.
- **Translations and extracted subtitles get the same processing as
  downloads** — HI removal, common fixes and credit removal only ran on
  provider downloads, so a German translation of an English CC track kept
  every marker. Translated subtitles and subtitles extracted from the video
  now run through the same processing, with the series' own settings, and
  the translation quality scores stay on their lines.

## [1.18.2] - 2026-10-29

### Fixed
- **Subtitle repair re-downloads from every provider** — Only OpenSubtitles,
  Podnapisi, SubSource, AnimeTosho, SubDL and Custom API could fetch a saved
  subtitle again; every other provider, including the catalog providers,
  failed with a provider error. Each download now keeps where it came from
  (without keys, tokens, cookies or passwords), and the repair fetches the
  file from there. Subtitles saved before this version from those providers
  are listed as unavailable with the reason instead of failing.
- **Manual and forced downloads keep their decision log** — Downloading a
  chosen result from the search dialog and downloading forced subtitles
  stored no decision log, so History could not show why the subtitle was
  chosen and the repair had nothing to fetch it from.

## [1.18.1] - 2026-10-29

### Fixed
- **Subtitle repair re-downloads from SubDL** — Every subtitle that came from
  SubDL failed to repair with "SubDL result carries no download path". The
  repair now downloads the original SubDL file again from its stored id
  (#230).
- **Path mapping for Sonarr and Radarr on Windows** — A Windows or UNC path
  such as `\\server\share\TV\...` kept its backslashes after mapping, so the
  file was not found. The remote prefix now matches with either `\` or `/`,
  and the mapped path uses `/` (#228).
- **Wrong-episode check and search with story/part numbering** — Classic
  Doctor Who releases numbered by story and part (`s01e06p2`, "Frontier in
  Space, episode 2", "State of Decay - 4 of 4") were reported as another
  episode and dropped from searches. A release that names the story title
  and part of Sonarr's episode title now counts as that episode; another
  part of the same story is still rejected (#229).
- **Wrong-episode check on multi-episode files** — For a file such as
  `S05E01-E03`, a subtitle for E02 or E03 was reported as another episode.
  Every episode in the file's range now counts (#229).

## [1.18.0] - 2026-10-26

### Added
- **Standalone series and movies use their own language profile** — A
  profile assigned to a standalone series or movie on the Library or movie
  page was ignored almost everywhere: the scan, the series page, searches,
  provider and scoring choice, the translation backend and the glossary all
  used the default profile. They now use the title's profile. The series
  page and the Library show it.
- **Subtitle health covers standalone series** — The series health scan and
  the nightly health sweep did nothing without Sonarr. They now scan the
  episodes of standalone series too, also next to Sonarr.
- **Rescanning a single standalone title** — Asking the Wanted scanner to
  rescan one standalone series or movie answered "Sonarr not configured"; it
  now rescans that series folder or movie file.

### Fixed
- **Every standalone episode keeps its id** — An episode that already had all
  its subtitles got a placeholder id, so its Tracks, Health, Combine and
  subtitle actions answered "not found", and the other episodes' ids changed
  with every rescan. Each episode file now has a permanent id, and all
  episode actions work for every episode.
- **Standalone and Sonarr/Radarr titles no longer mix** — With Sonarr or
  Radarr configured next to watched folders, a standalone series or movie
  could pick up the settings, profile, glossary or cleanup switch of the
  Sonarr series or Radarr movie with the same number, and a Radarr movie
  page could show a standalone movie instead. The settings overview of a
  Sonarr series or Radarr movie could also carry the name of a standalone
  title with the same number. Standalone titles now have their own ids, and
  pages, names and settings stay with the right title.
- **Fewer false "subtitle of another episode" findings for standalone
  anime** — The repair scan flagged releases that count episodes from the
  start of the show ("One Piece - 892" for season 21 episode 1). It now
  uses the AniDB episode number when it knows it and leaves such numbers
  alone for anime otherwise. Real mix-ups are still found.
- **Standalone files are checked where they are used** — A standalone
  episode or movie file is only used when it still lies inside its series
  folder or a watched folder, also after a symlink was changed.
- **Existing standalone settings keep working, nothing is moved** — Profiles,
  settings, glossary terms and fansub preferences saved for standalone
  series and movies before 1.18 stay where they are; no upgrade step
  rewrites them. A standalone title keeps using them as long as Sonarr (for
  series) or Radarr (for movies) is not configured and nothing shows it ever
  was (a saved Sonarr/Radarr address, or wanted items, translation jobs or
  queue entries with Sonarr/Radarr ids). New changes are stored per title:
  the first change copies the title's old settings along, so the others are
  kept. With Sonarr or Radarr configured, its settings are never used for a
  standalone title with the same number.
- **The absolute-order switch of a standalone series stays on** — The
  standalone series page always showed the AniDB absolute-order switch as
  off after a reload, although the setting was saved and used. It now shows
  the saved value.
- **The series health scan saves its results** — Scanning a whole series
  for subtitle problems ran without access to the database. For a standalone
  series it stopped before scanning anything, and for a Sonarr series the
  results were not saved, so the episode pages did not show them afterwards.
  The scan now finishes and saves its findings for both.
- **A new standalone title no longer inherits a deleted title's settings** —
  On SQLite, a series or movie added after another one was deleted could get
  the deleted title's number, and with it its language profile, its
  settings (including the switch that removes foreign audio and subtitle
  tracks) and its glossary terms. Numbers are no longer reused, and deleting
  a standalone title now also deletes its profile assignment, settings,
  fansub preferences and glossary terms. The upgrade makes sure no number of
  an earlier deleted title is handed out again.
- **The series health scan finds Sonarr's files and their sidecars** — The
  scan of a whole Sonarr series, and the nightly sweep, used Sonarr's own
  file paths without the path mapping, so with a mapping (for example
  `/tv` → `/media`) they checked no episode at all and still reported
  success. They also ignored subtitle files next to the video, reported
  those episodes as missing a language and overwrote the findings of a
  single-episode scan. All scans now open the same files, and a series
  scan that finds no file says so. The nightly sweep now resumes where it
  stopped the night before instead of starting over at the first series,
  and pauses itself before its time limit instead of being cut off with
  an error.
- **Health scans report their progress** — The progress and finish events
  of a series health scan were dropped, so the page never learned that the
  scan was done. It now shows a message when the scan finishes. Three
  other events (batch processing and a failed wanted search) were dropped
  the same way and now reach the UI, hooks and webhooks.
- **Removing a watched folder removes its titles** — Deleting a watched
  folder left its series and movies in the library. They are now removed
  with their wanted items, settings and health findings, unless another
  watched folder still covers them (also through a symlink or as a season
  folder of the series). If a remaining folder cannot be read, nothing is
  removed. A scan that is running while the folder is removed no longer
  brings its titles or their wanted items back, and a scan requested
  during a running scan is no longer dropped but runs once the current one
  ends. Removing the same folder twice at once no longer fails. Files on
  disk are never touched.
- **Changing a watched folder's path no longer duplicates it** — Saving a
  watched folder with a new path created a second folder and left the old
  one unchanged. The folder is now updated in place, and a path another
  folder already uses is refused.
- **The settings overview of a Sonarr series or Radarr movie loads** — A
  Sonarr series or Radarr movie with no saved settings and no wanted items
  showed "not found" in its settings overview. It now shows the inherited
  values.
- **Health turns unhealthy when the database upgrade fails** — When the
  database upgrade at startup failed, Sublarr kept running on the old
  schema and still reported itself healthy. `/api/v1/health` now answers
  503 "unhealthy" with the reason, so Docker marks the container unhealthy,
  and the dashboard shows a red banner.
- **Recap files are not taken for the episode before them** — A subtitle
  named like "Show - 11.5.srt" (a recap between episodes 11 and 12) could
  be saved for episode 11. The recap number is now also recognised right
  before the file extension.
- **OpenSubtitles gives no series bonus for an episode title** — When
  OpenSubtitles named another series as the parent but no IMDb id, an
  episode whose own title matched the searched series still counted as
  the right series and was ranked too high.
- **Phone layout** — Settings pages, Settings → Connections (where the
  watched-folder buttons could not be tapped), series pages (the episode
  list scrolls on its own), Activity and Logs no longer scroll sideways on
  a phone. Series with many seasons get a
  scrollable season strip on every screen size.
- **German UI** — The series page stats, the season summary, "Add instance",
  the Connections breadcrumb and the "Advanced" badge were English in the
  German interface (or German in the English one) and are now translated.

### Security
- **Standalone files outside the media folder are no longer touched** — A
  standalone series folder that was a symlink out of the media folder let
  search, download, the health scan and the nightly health auto-fix read and
  rewrite subtitle files outside it. Every standalone episode and movie file,
  and every sidecar the auto-fix rewrites, must now also lie inside the media
  folder. The scanner and the folder watcher no longer pick up files behind
  symlinks that lead outside it (one log line says how many were skipped),
  and a watched folder that itself leads outside it is not scanned. The
  series page, bulk actions, the sidecar list and the health scans no longer
  look into a series folder that leads outside it, and Wanted search,
  download, embedded extraction and translation skip stored standalone
  items whose file now lies outside it (the item is kept).

### Changed
- **Watched folders must be inside the media folder** — A watched folder
  outside the media folder was accepted with only a log line. Its files were
  scanned into the library, but search, download, sync and the track tools
  refused them. Adding or moving a folder there is now refused with a
  message that says how to mount it, and the settings mark existing folders
  outside the media folder. The add and edit forms also show the server's
  reason instead of a generic "could not add the folder".
- **Standalone ids in the API are negative** — The library, series and movie
  responses give standalone series, movies and episodes a negative `id`; the
  database row id is in `standalone_id`. The old positive ids keep working
  when Sonarr or Radarr is not configured. Sonarr and Radarr ids are
  unchanged. The series and movie lists under `/api/v1/standalone/` keep
  their positive `id` and now also carry `standalone_id` and `source`.
- **Database migrations wait for each other on PostgreSQL** — Two instances
  starting at once could read the old database layout while the other was
  still saving its changes. The second one now waits until the first is
  done.

## [1.17.4] - 2026-10-25

### Fixed
- **Live updates work when Sublarr is not opened via localhost** — Socket.IO
  only accepted the origins in `SUBLARR_CORS_ORIGINS`, which defaulted to
  localhost. Opened through a LAN IP or a domain, the page loaded but every
  live connection was refused, so progress, toasts and queue updates never
  arrived and no error showed. Sublarr now always accepts its own origin
  (matched against the `Host` header); `SUBLARR_CORS_ORIGINS` defaults to
  empty and only adds other origins. `X-Forwarded-*` headers are not
  trusted, so a reverse proxy has to pass the original `Host` on (Traefik
  and Caddy do by default; nginx: `proxy_set_header Host $http_host;`).

## [1.17.3] - 2026-10-25

### Security
- **No more probing of files outside the library** — The web UI's file
  serving, the translate and sync endpoints and duplicate cleanup revealed
  whether a path outside the media folder exists; the file serving did so
  without a login. They no longer do. The alass reference subtitle must be
  inside the media folder like the other paths, and a manually chosen
  subtitle's language must be a language code.
- **Error responses no longer carry exception text** — Failing API calls
  answered with the raw exception, which could include file paths, library
  internals or a request URL with an API key in it. They now return a short
  message and the request id; the details are in the log. Connection tests
  keep the reason, with credentials removed.
- **Log lines cannot be forged** — A line break in a logged value (a file
  name, a request parameter) started a fake log record. Line breaks in
  logged values are now written as `\n`.
- **Audit log lines no longer include part of the API key** — They show a
  short fingerprint instead.
- **undici updated to 6.29.1** in the Discord helper tool (two
  denial-of-service advisories).

### Changed
- **Translation is no longer labelled beta** — The Translation settings page
  opens with a neutral intro instead of the "Beta Feature" warning, the BETA
  pills on the Settings tile and in the enable dialog are gone, and the AI
  quality check drops its "Experimental" prefix. Translation stays off by
  default and still needs an explicit enable; the "use at your own risk"
  note and the acknowledgement stay, because the result depends on the
  backend and model you choose. The enable dialog names any configured
  backend as the requirement, not only Ollama.
- **Security scanners report in the CI log** — CodeQL is removed; bandit,
  Semgrep and Trivy print their findings in the CI job log instead of the
  GitHub Security tab. The blocking checks are unchanged. Third-party
  GitHub Actions are pinned to commit SHAs and workflows default to
  read-only permissions.

### Fixed
- **A new install opens the setup wizard** — A first visit landed on an
  empty dashboard; the guided setup was only reachable from Settings →
  General. A fresh install now opens it once. Existing installs are not
  sent there. The Language and Automation steps also showed a raw key
  instead of their title.
- **Standalone mode can search and download subtitles for an episode** (#226)
  — Without Sonarr, searching an episode from the series page, the
  interactive search and downloading a picked result all failed with
  "Sonarr not configured". They now find the episode in the scanned folders
  and use the same search and download as the Wanted page, also for episodes
  that already have all their subtitles. The episode history works too.
- **Standalone series search finds the missing episodes** — "Search all
  missing", the season search and the Library multi-select search reported
  nothing to search for a standalone series, and the series page's skip and
  accept buttons did nothing. They now find the series' wanted episodes.
- **Standalone episode subtitle list and glossary suggestions** — The Tracks
  panel's list of subtitle files stayed empty and the glossary found no
  candidate terms for standalone series. Both now work without Sonarr.
- **Library auto-sync and batch processing cover standalone media** — Bulk
  auto-sync from the Library page queued nothing without Sonarr, and
  standalone movies were skipped by every bulk sync. Batch subtitle
  processing reported "started" but did nothing. Both now process the
  standalone series and movies. The auto-sync start message also shows the
  number of queued files again instead of an empty count.
- **Series NFO export works** — The NFO export button on the series page
  always failed, with or without Sonarr. It now writes the NFO files for the
  series' subtitles, standalone series included.
- **Standalone cleanup switches are respected** — Saving the foreign-track
  cleanup switch or a track policy for a standalone series or movie paused
  the foreign-track cleanup for the whole library. The switch was also
  ignored after a download, so a series with cleanup turned off could still
  have tracks removed, and the series page always showed "inherit". The
  switch and policy now apply to that series or movie only, and the page
  shows the saved value.
- **Requeued standalone episodes stay on their series page** — When a
  subtitle was rejected as belonging to another episode, the new search
  entry lost its link to the standalone series or movie until the next scan.
- **Series cleanup reaches every standalone episode** — Deleting subtitles
  for a standalone series and extracting embedded tracks for it only
  covered episodes that were still missing a subtitle. They now cover every
  episode file in the series folder.

## [1.17.2] - 2026-10-24

### Security
- **Notifications no longer follow redirects** — Apprise is updated from
  1.9.2 to 1.13.1. Older versions followed HTTP redirects from notification
  endpoints by default (PYSEC-2026-4200), so a notification URL that
  redirected could send the message somewhere else.
- **setuptools updated** — setuptools had been held below 81 because
  ffsubsync's voice detection needed `pkg_resources`. The current webrtcvad
  no longer does, so the hold is lifted and setuptools moves to 84.1 or newer
  (GHSA-xmj3-9gf7-h52w, PYSEC-2026-3447). The CI vulnerability check now runs
  without exceptions.
- **follow-redirects updated to 1.16.1** — The frontend's HTTP client pulled
  in a version that could keep credential headers across a cross-origin
  redirect. The browser build does not use it, but the shipped lockfile no
  longer carries it.

## [1.17.1] - 2026-10-24

### Fixed
- **A release reports its own version** — The 1.17.0 image reported itself
  as `1.17.0-rc.15`, the release candidate it was promoted from, in the
  settings, the health endpoint and the usage statistics. Release images are
  now built from the tested release candidate's code with the release's own
  version.
- **The Sonarr/Radarr path mapping matches whole folders** — The path
  mapping for Sonarr and Radarr paths took the first pair whose remote prefix
  was a plain string prefix: `/data/movies=/mnt/movies` also rewrote
  `/data/movies-4k/...`, a general pair listed first shadowed a specific one,
  and a trailing slash on one side only glued the rest of the path onto the
  folder name (`/mnt/tvShow/...`). Pairs now match whole folders only, the
  longest matching pair wins in any order, and a trailing slash on either side
  is fine, the same rules the media server mapping follows since 1.17.0.
- **The media server form shows the path mapping once** — Every media server
  showed its Path Mapping field twice, both bound to the same value.
- **The repair says where a subtitle of another episode goes** — The finder's
  description said the file is kept until a replacement is saved; it is moved
  to the subtitle trash, where it can be restored.

## [1.17.0] - 2026-10-24

### Added
- **Media server path mapping takes several pairs** - The path mapping of a
  Plex, Jellyfin, Kodi or Shoko server held one `from:to` pair, so a server
  that mounts each library under its own root (`/media/tv` as `/data/tv`,
  `/media/movies` as `/data/films`) could only be mapped for one of them,
  and every subtitle for the other ended in a full library scan. Pairs can now
  be separated with `;`, and the longest matching one is applied. A single
  pair works as before, and a trailing slash on either side of a pair is
  fine. (#223, thanks @azuretek)
- **Subtitle repair restores letters saved as "�"** — Files an older version
  saved with "�" in place of umlauts, accents or Cyrillic are found by the
  repair scan. The repair downloads the original again and takes over the
  letters line by line, only where a line matches the original exactly apart
  from the "�"; lines edited since and the file's timings stay as they are.
  A file where some lines could not be proven this way is listed as partly
  repaired, so the "�" left in the lines you edited can be fixed by hand.
  Every file a pristine backup can restore is repaired first, without any
  download; "Backups only" stops there and leaves the provider allowance to
  the wanted search. When one provider's daily allowance runs out, the pass
  carries on with the others, and a dry run downloads nothing. A file that
  cannot be written fails on its own instead of ending the pass.
  A sidecar quarantined as another episode's subtitle is left alone: the
  repair used to restore it from its backup, which made the wrong subtitle
  look genuine again.

- **Find subtitles of another episode that are already saved** — Subtitles
  saved before the new episode check (for example season 1's twelfth episode
  on S02E12) were never looked at again. The subtitle repair in the system
  settings now lists saved subtitles whose release names another episode and
  can search for them again. It checks them with Sonarr's absolute numbers and
  episode titles, as the search does, and leaves a bare number under "Part 2"
  alone, because only the split of the season says which episode that is. A
  release whose title Sonarr assigns to another season is listed too
  (``Dr Stone - Science Future - 10``, season 4, saved for S03E10). Each is
  blocked for that episode only, its file goes to the subtitle trash (one
  batch you can restore from there), and the series is rescanned once. The
  episode stays in the wanted list until a replacement is saved, and the same
  bytes from another provider are refused. Earlier release candidates kept the
  wrong file next to the video until then, and one job after another took it
  for an existing subtitle: the wanted scan's cleanup, the translator (a
  translation queued from a downloaded source answered "already exists" and
  closed the episode) and the sync. Files quarantined that way are moved to
  the trash by the next full wanted scan; one you restored yourself stays.

### Changed
- **Usage statistics are described as pseudonymous** — The opt-in usage
  statistics are linked by a random install ID, so the consent card and the
  settings toggle no longer call them anonymous. They say the IP address is
  not stored, link the privacy policy and name the controller.
- **Settings > About names the maker** — The line "A project by <abrechen2 />"
  below the version links to www.abrechen2.de.

### Fixed
- **The subtitle repair no longer downloads the same unprovable files every
  day** — When a downloaded original could not prove the damage, the repair
  forgot that, so every pass and every daily resume fetched those files first
  and spent the quota on them again. It now remembers them and only checks a
  file again once it has changed on disk.
- **A deleted OpenSubtitles file no longer stops OpenSubtitles for the day** —
  OpenSubtitles answers a request for a file it no longer has with the same
  status code it uses for a spent daily quota. Sublarr read every such answer
  as the quota, so one deleted subtitle stopped all OpenSubtitles downloads
  until midnight UTC, both in the wanted search and in the subtitle repair. A
  missing file now fails on its own, and the next one is tried.
- **Provider credentials no longer save one letter at a time** — The text and
  password fields in a provider's settings saved on every keystroke. After the
  first save the page reloaded the password as hidden, the field emptied, and
  the next letter started a new one-letter password, so an account login such
  as OpenSubtitles VIP never took effect. The fields now save once, when you
  leave the field or press Enter, and typing and deleting again no longer wipes
  a stored password.
- **Restoring from the subtitle trash never overwrites** — A subtitle saved at
  the same place since it was trashed was replaced by the restored file, and
  the batch was deleted afterwards, so the newer subtitle was lost for good.
  The restore now leaves that file alone and keeps the old one in the trash.
- **The subtitle repair works on SQLite installs** — Scanning for damaged
  subtitles used a query only PostgreSQL understands and failed with a server
  error on every install that keeps its data in SQLite.
- **A subtitle of another episode no longer stays for good** — When the sync
  found a downloaded subtitle shifted by more than the allowed limit, or
  running past the end of the video, it left the file alone and gave up, and
  because a subtitle was on disk the episode was never searched again. Such a
  subtitle is now put on the blacklist for that episode — the same subtitle
  stays available for the episode it belongs to — and the episode is searched
  again at once, even if the episode was waiting out a long retry delay. The
  wrong file is moved to the subtitle trash; only that file's content
  counts, so a new subtitle saved right away is accepted, and the same wrong
  file put back later is caught again, even when it is restored with its old
  date and size. Putting such a subtitle on the
  blacklist yourself blocks it for every episode. Manual uploads and
  subtitles you edited are never touched.
- **A subtitle that does not fit the video's length is not saved** — A
  subtitle for the double-length Blu-ray first episode (45 minutes) was saved
  for a 24-minute episode, and the sync then shifted it by 5 seconds as if it
  fitted. A downloaded subtitle that runs well past the end of the video (more
  than 10 % or 2 minutes), or covers less than half of it, is now skipped and
  the next candidate is tried. Forced and signs subtitles may cover little of
  the video. The sync also refuses a subtitle that runs past the end of its
  video. Both checks are skipped when the video's length is unknown.
- **A sync without a measured offset no longer counts as done** — When
  ffsubsync finished without printing an offset, Sublarr read that as a shift
  of 0 ms and booked the subtitle as synced. It is now a failed sync. All
  sync paths read ffsubsync's output the same way.
- **An auto-disabled provider no longer pushes wanted items to a 30-day wait** —
  When no provider answered because one was auto-disabled by Sublarr itself
  or its circuit breaker was open, the item was charged a provider error each
  time and reached the 30-day retry after five searches. Such a search is now
  retried after 6 hours, like one that ran into Sublarr's own request budget.
- **A path mapping matches whole folders only** — ``/media/movies:/data/films``
  also rewrote ``/media/movies-4k/...`` to ``/data/films-4k/...``, a folder the
  media server does not have.
- **Subtitles that are not UTF-8 keep their letters** — A subtitle saved in an
  older encoding (Windows-1250/1251/1252/1253, Greek, Cyrillic, Turkish,
  Hebrew, Chinese GBK/Big5, ...) was written to disk with every umlaut,
  accent or non-Latin letter replaced by "�", from every provider and from
  manual uploads. Sublarr now reads each file in the encoding its language was
  written in, or the one the provider detected, and saves it as UTF-8. UTF-16
  subtitles are accepted instead of being rejected as binary data. The check
  that catches subtitles in the wrong language now also works for these files.
  The editor, the subtitle tools, the health check and the re-encode fix use
  the same detection, and tools that open an existing subtitle no longer fail
  on a non-UTF-8 file. Files already saved with "�" are restored by the
  subtitle repair (see Added).
- **Archive members with non-Latin names are found** — A subtitle inside a ZIP
  or RAR whose name had no Latin letters (``简体.srt``) was skipped.
- **Different subtitles no longer count as duplicates** — Two non-UTF-8 files
  of the same shape could get the same content hash.
- **Catalog providers get the details they search by** (#220) — TsukiHime
  never searched an episode because Sublarr did not pass the AniDB episode
  number, and dropped a movie's AniList id. Both are passed now. Episodes
  need Shoko, the only source of the AniDB episode id and number, and
  only a search given an AniList id (from the API) reaches it for a movie,
  since Radarr has none. CinemaZ and AvistaZ never searched at all: they read
  only the release page a file was grabbed from, which Sublarr did not know.
  The wanted search now takes it from the Sonarr/Radarr history, so files
  grabbed from those trackers are searched there. The history is read only
  when CinemaZ or AvistaZ is enabled, once an hour per episode or movie. The
  frame-rate checks of SubsSabBz, SubsUnacs and Titulky now get the file's
  frame rate from Sonarr/Radarr, without an extra request.
- **A subtitle for another episode is no longer downloaded** — Season 2
  episodes got season 1's subtitle of the same number
  (``Clevatess - S01E12`` for S02E12, ``[SubsPlease] Clevatess - 12``), and
  catalog providers such as subtitlecat handed out a neighbouring episode
  (``Overgeared_S01E03`` for S01E04), because the series and episode points
  alone cleared the minimum score. Every result whose name states a different
  season or episode is now dropped before scoring, for every provider. Absolute
  naming (``S01E24`` or ``- 24`` for absolute episode 24), season packs of the
  right season and hash matches are kept. A result that names no episode at
  all is only used when the provider matched the episode itself. Numbering
  such as ``1x5`` counts too, and so does the name of the file a provider
  takes out of an archive: ``Show.S02E05.zip`` holding ``Show.S01E05.srt`` is
  skipped for the next candidate. A batch such as ``Death Note - 13-24`` or
  ``Re-Creators - 01 ~ 22`` counts for every episode in its range, and
  continuous numbering (``My Hero Academia S03E39`` for S03E01, absolute 39)
  or the episode's own title in the release name counts as that episode. A
  sequel named by its own title is read through the alternate titles Sonarr
  lists for each season: ``Strike Witches - Road to Berlin - 05`` is S03E05 and
  ``Psycho-Pass 2 - 01`` is S02E01, while ``Bahamut Genesis - 01`` (season 1)
  is not S02E01; ``S01E 07`` reads as S01E07. The decision log lists the
  dropped results and why.
- **OpenSubtitles no longer hands out another series' episodes** — A title
  search for "To Love-Ru" returned episodes of "Dare to Love Me" and "An
  Archdemon's Dilemma", and they were saved because the series check compared
  the query with the episode's own title. A result whose parent IMDb id is
  another series is now dropped, and only the series' own title or one of its
  Sonarr aliases counts as a series match.
- **AnimeTosho no longer takes a bare episode number for a later season** —
  A release such as ``[SubsPlease] Clevatess - 12`` names no season, so it now
  only matches episode 12 of season 1, or the episode whose absolute number is
  12.
- **Sonarr's absolute episode numbers are used for matching** — Releases
  numbered absolutely are recognised by the absolute number Sonarr reports,
  also without an AniDB mapping or Shoko. Searches still use absolute numbers
  only for series set to absolute order; for those, Sonarr's number is now the
  fallback when AniDB has no mapping.

## [1.16.0] - 2026-10-09

### Added
- **43 more subtitle sources from the Bazarr+ provider catalog** — Sublarr
  takes over the providers of the Bazarr+ Provider Hub catalog that it did not
  have yet, among them AvistaZ, CinemaZ, HDBits, KaraGarga, SubCentral,
  Titulky, Subtitlecat, Ktuvit, RegieLive, SubHD and many sources for single
  languages (Greek, Bulgarian, Romanian, Estonian, Latvian, Turkish, Chinese,
  ...). They are off by default: switch on "Catalog providers" in the provider
  settings, then enable each source you want; some need an account. The code
  is a reviewed, pinned copy of the catalog (MIT, LavX) and every file is
  checked against its recorded hash before it is loaded. Providers that need
  the cloudscraper/Js2Py stack are not included.
- **Every ISO 639-1 language can be chosen** — The language picker offered 64
  languages; it now offers all 183, from Belarusian and Welsh to Khmer, Kurdish
  and Yoruba, with German and English names. Three-letter tags of these
  languages (``bel``, ``wel``, ``tib``, ...) are recognised on tracks too.
- **Provider settings support switches and choice lists** — Settings that are
  yes/no or one of a few values are shown as a checkbox or a dropdown instead
  of a text field.

### Fixed
- **Auto-sync keeps long signs and karaoke lines** — ffsubsync caps every
  event at 10 seconds in the file it writes, so each sync cut signs, ED
  karaoke and long lines to exactly 10 seconds — 120 lines of one episode on
  a real library, about 18 files a day. Sublarr now takes only the measured
  shift from ffsubsync and applies it to the original subtitle; nothing else
  about the file changes. This also covers the manual sync engines, which
  now reject a stretched timeline too.
- **List pages no longer fail on absurd page numbers** — A page number large
  enough to overflow the database offset made the wanted list answer with a
  server error. Page and page size are now clamped on every list endpoint.
- **Plex scans only the folder that got a new subtitle** — The item lookup used
  a search filter that the Plex library rejects before anything reaches Plex,
  so every subtitle ended in a full scan of every Plex library, movie libraries
  included for an episode (GH #219). Sublarr now asks Plex for a partial scan
  of the episode's or film's folder in the library that contains it. Only when
  no library contains that folder — usually a path mapping that does not match
  Plex's view — are libraries of the matching type scanned in full.
- **AnimeTosho no longer picks attachments it cannot download** — The feed
  hands out a bare file name instead of a storage address for some
  attachments. Such a candidate could win the search and then fail with a 404;
  it is now skipped.

## [1.15.2] - 2026-10-03

### Fixed
- **Common Fixes no longer break typeset ASS subtitles** — The overlap fix
  shortened every event that overlapped the next one, which is right for SRT
  but wrong for ASS/SSA, where overlaps are deliberate (karaoke syllables,
  layered signs). Typeset releases lost their karaoke and signs to
  zero-duration events — 515 of 5033 ASS files on a real library. The overlap
  fix now applies to SRT only.
- **Auto-sync no longer stretches subtitles** — ffsubsync sometimes decided a
  subtitle was timed for another framerate and stretched the whole timeline by
  about 4 %, leaving the end of an episode up to a minute out of sync. Every
  such result on a real library in one day was wrong. A sync that would
  stretch the timeline is now rejected and the subtitle is left as it was.

## [1.15.1] - 2026-10-02

### Fixed
- **Typeset ASS subtitles up to 20 MB are accepted** — The sanitizer rejected
  every subtitle above 5 MB, which threw away heavily typeset ASS files
  (signs, karaoke, drawings) of 5.5–14.7 MB from AnimeTosho — 16 episodes in
  one day on a real library, each downloaded again on the next search. ASS/SSA
  may now be up to 20 MB; SRT/VTT keep the 5 MB limit.
- **Machine-translated episodes stay with the re-seek** — An episode served by
  Sublarr's own translation was turned back into a normal "wanted" item by the
  next library scan, so the search for a genuine original never reached it.
  Such episodes now stay provisional, a found original no longer outlives that
  state, and a genuine download that replaced a translation is no longer
  mistaken for one.
- **Cleanup sidecars confirmation** — The dialog no longer warns that the
  action cannot be undone; removed sidecars go to the restorable trash.

### Changed
- **Remux backups are instant** — The original kept in the trash after a track
  removal is now a hardlink instead of a full copy where the filesystem allows
  it. On Unraid every backup used to be a full copy (one two-hour film took 26
  minutes), which made nightly cleanup runs overrun their time limit. Where a
  hardlink is impossible, a real reflink is tried, then a copy.

## [1.15.0] - 2026-10-01

### Added
- **Track variant policy for foreign-track cleanup.** Foreign-track cleanup
  used to decide by language tag alone, so every variant of a kept language
  survived — a real-world episode kept English Forced, English, English SDH
  and German out of 19 tracks. Four new settings under **Settings →
  Subtitle Automation → Foreign-Track Cleanup** now control this, for the
  cleanup after a download and for the scheduled foreign-track sweep alike
  (the sweep's Cleanup rule has no controls of its own for them):
  - **Track variant mode** — *Keep all* (today's behaviour, still the
    default) or *One main track per language*, which keeps a single best
    track per kept language (preferring ASS over SRT/VTT over an image
    track, then the default flag, then more dialogue lines).
  - **Keep forced** — also keep one forced/Signs-&-Songs track per language
    (on by default).
  - **Keep SDH** — also keep one hearing-impaired track per language (off by
    default; only takes effect in *One main track per language*).
  - **Sidecar policy** — *Keep embedded* (default) or *Drop if a real
    sidecar covers the language*, which removes the embedded main track once
    a genuine subtitle file for that language sits next to the video. A
    machine translation or a sidecar of unknown origin never counts as
    "real" for this — only a subtitle actually downloaded from a provider,
    uploaded by hand in Sublarr or extracted by Sublarr does, and only while
    the file on disk is still that subtitle (same format, not rewritten
    since by anything but a Sublarr sync, not a forced track), so a
    translated placeholder can never cause an embedded track to be
    stripped. Syncing a genuine subtitle (auto-sync after download or a
    manual sync) keeps it genuine. One put back from a backup or rolled back from
    the history counts as unknown origin until it is downloaded again.
  - A kept language never loses its last subtitle track through this
    feature, even under *One main track per language* or the sidecar policy.
  - All four settings can be overridden. For a series, in the series
    settings panel, next to the existing Foreign-Track Cleanup on/off
    override. For a movie, in the subtitle-settings card on the movie's
    detail page — movies have no separate on/off switch for the cleanup
    itself, only these four overrides; the global setting decides whether
    cleanup runs at all.
  - The scheduled foreign-track sweep now also honours a series' Foreign-Track
    Cleanup *off* override and leaves that series' files untouched.
  - Every file the cleanup touches can now be previewed per track: the
    cleanup card's example files list each track's language, format, kind
    and verdict, and the series page gets a live "preview this episode"
    check — both read-only, before anything is rewritten.
  - Existing installs keep exactly today's behaviour until this is changed.
- **A size limit for the foreign-track sweep.** *Settings → Subtitle
  Automation → Foreign-Track Cleanup → Largest file (GB)* skips files above
  the size. The sweep rewrites a whole container to drop a few subtitle
  tracks, so its cost follows the file size while its benefit does not: one
  2160p film measured 49 minutes to remux and 47 more to move the 70 GB
  original to the trash, for a few hundred kilobytes of subtitle track. Set
  it to something like 20 to keep episodes in scope and leave films alone.
  Default 0 = no limit, which is what every install does today. Files above
  the limit are not counted as affected and never enter a sweep generation;
  the limit in force is named in the enumeration log line so a shrunken
  "affected" count cannot be mistaken for an empty library. To restrict the
  sweep by folder instead, the foreign-tracks cleanup rule's include/exclude
  paths already do that and are unchanged.
- **Opt-in usage statistics record how far an install got.** Four yes/no
  markers — setup finished, library scanned, scheduler ran, first subtitle
  downloaded. The published figures could say how many installs exist and how
  many are still active, but nothing about where the others stopped. No counts,
  sizes or names are added, and this is still sent only with statistics
  switched on.

### Fixed
- **The foreign-track sweep honours a narrowed scope right away.** Changing
  the cleanup rule's include/exclude paths or the "Largest file (GB)" limit
  only filtered the next library walk, and a keep-list reset skipped that
  walk — so the sweep went on rewriting files from its old worklist that the
  new scope excludes (on one library: 2160p films after the rule was limited
  to the anime folder). Every file is now checked against the current scope
  right before it is probed or rewritten, and files outside it are dropped
  from the worklist. A change of paths or size limit also starts a fresh walk,
  so a widened scope finds its new files without waiting for the weekly rescan.
- **Applying a comparison in the subtitle editor no longer overwrites a newer
  save.** The editor's comparison view wrote its merged result without checking
  the file, so a tab left open overwrote a save made elsewhere since. It now
  sends the version it loaded and gets "the file changed since it was loaded"
  instead of a silent overwrite — the check the editor's own Save already had.
  Its backup also goes where every other tool puts it (`episode.bak.ass`, not
  `episode.ass.bak`), so the editor's backup and restore find it.
- **Converting a subtitle no longer overwrites an earlier conversion.** A
  second conversion to the same format replaced `*.converted.<format>` without
  asking, including one edited by hand since. It now stops with a clear message
  and leaves the file alone.
- **The waveform editor no longer leaves temp files behind** when extracting
  the audio fails or times out.
- **A foreign-track remux that fails its own check is not repeated for five
  days.** When the rewritten file did not match the original — a shorter
  duration, a missing stream, a suspicious size — the original stayed untouched,
  but the automation queue retried the same remux up to ten times; one episode
  was rewritten five times in a day for the same duration mismatch. It is now
  recorded as failed after the first attempt, as the library sweep does, which
  now also recognises a duration mismatch as a failed check instead of retrying
  it. A busy media slot is still retried.
- **A full wanted scan of a large library is no longer reported as abandoned.**
  The scan every sixth cycle took 64 minutes on a library of 10 700 items and
  finished normally, but its one-hour limit had already logged it as abandoned
  with an error. The limit is now two hours; it never stopped the scan anyway.
- **Sublarr works behind a reverse proxy with a path prefix.** Since 1.14.0 the
  prefix reached the web app through an inline script that the app's own
  Content Security Policy blocks, so under a prefix such as `/sublarr` the
  pages loaded but routing and every API call went to `/`. The app now reads
  the prefix from the page's `<base>` element, which the server already set
  correctly. The first-load login, subtitle and backup downloads, the media
  stream, the OCR preview, live updates and the webhook URLs shown for Sonarr,
  Radarr and Jellyfin carry the prefix as well — the webhook URLs you copied
  from that page before were missing it.
- **Subtitles removed by "Wanted → Cleanup sidecars" can be restored from the
  Trash page.** The cleanup moved them into the remux trash, which the Trash
  page does not list, so the files were still on disk but out of reach. They
  now go into a regular sidecar trash batch, which lists and restores like any
  other deleted subtitle.
- **A translation the security check cannot read is no longer saved.** The
  translated file used to be written first and checked afterwards, so a result
  the check could not read stayed on disk, and the subtitle that was there
  before was already replaced. The result is now repaired and checked before
  anything is written; if the check fails, the translation fails and the
  previous subtitle stays.
- **The Bazarr migration imports for real.** The wizard under System →
  Migration never sent anything to the server: its preview showed made-up
  counts and "Import" imported nothing. The "Bazarr Migration" button under
  API Keys read the file but its confirm step called an endpoint that does
  not exist. Both now use the real import: upload Bazarr's `config.yaml` /
  `config.ini`, its `bazarr.db`, or a ZIP of the folder, see what each
  setting would replace, and confirm. Along the way the importer itself was
  fixed. It built Sonarr/Radarr addresses without `http://`, SSL or the URL
  base, so `ip: 10.0.0.5` became `10.0.0.5:8989`. It read a bare `bazarr.db`
  as a text config. It took the OpenSubtitles login from the legacy section
  Bazarr leaves empty. It wrote addresses without the SSRF check that saving
  settings applies. And it left the Sonarr/Radarr clients on the old values
  until a restart. Download history is not imported.
- **A schedule changed to another type survives a restart.** Switching a job
  from "every N hours" to a time-of-day schedule (for example the sweep's
  "only at night") was reset to the default at the next start, because the
  start-up check took it for an outdated built-in schedule. Schedules set in
  the settings are now remembered as your choice.
- **Config import checks values like saving does.** A backup with an invalid
  choice for a setting could make every settings read fail after import; such
  keys are now skipped and listed in the import result.
- **The cleanup after a movie download honours the movie's own switch.** A
  movie with foreign-track cleanup switched off was still cleaned when the
  global setting was on; only series switches were read. When a title's
  switch or language profile cannot be read, the cleanup waits and is retried
  instead of falling back to the global setting or the default profile, which
  could strip more than configured.
- **Settings with a fixed set of choices reject anything else on save.** The
  track policy settings could be saved with an arbitrary value through the
  API; the cleanup then fell back to its safe default, but the stored value
  stayed wrong. Unknown values are now refused with a clear error.
- **A subtitle restored from the subtitle trash counts as unknown origin**,
  like every other restore, so it can never make an embedded track look
  redundant under the sidecar policy.
- **"Run now" is refused while a manual run of the same job is still
  running**, as promised; before, a second click during a long run was
  queued.
- **Sizes above 1 TB show as TB** instead of "1024.0 GB", and the sweep's
  pause reason is shown translated.
- **A search no provider answered no longer counts as a miss.** When every
  provider was skipped for the moment (our own request limit full, daily
  budget used up, API keys cooling, provider paused) or failed, the search was
  still booked as "nothing found". Three of those put an episode into
  slow-mode; on the reference install that was true for 9 in 10 slow-mode
  episodes. Such a search is now booked as a temporary provider problem, which
  does not use up the episode's search attempts.
- **Slow-mode searches again.** An episode in slow-mode was meant to be
  searched once a month, but when its month was up it was charged another
  miss and skipped without asking any provider — and after three months given
  up for good. It is now searched. An episode that hits a temporary provider
  problem while in slow-mode no longer drops out of the rotation either.
- **Upgrades no longer trade a real subtitle for a worse one, or for none.**
  OpenSubtitles reports a subtitle's format only once it is downloaded, so an
  SRT could pass as an "SRT to ASS upgrade" and replace an existing, usually
  better SRT — again on every library scan (783 times in four days on the
  reference install). An upgrade now needs content that really is ASS. The old
  subtitle is only removed once the new one is saved: before, a failed save
  ("Subtitle too large") left the episode with no subtitle at all. A rejected
  upgrade now waits like any other miss instead of being searched on every run.
- **No machine translation next to a real subtitle, on any path.** The
  sidecar translation, the automation queue and standalone-library items still
  translated beside an existing target-language subtitle. A real subtitle on
  disk (under any name, `.de.srt` or `.ger.srt`) now stops every translation
  step.
- **SubDL downloads again (#212).** SubDL found subtitles but none was ever
  downloaded: the language came back as a name ("English") instead of a code,
  and the download link was read from a field that does not exist. Season
  packs now yield the requested episode (unpadded numbers like `ep3`, the
  right season) or are skipped, RAR archives are opened, an outage is reported
  as an error rather than "no results", and hearing-impaired flags and the
  release year are used.
- **API keys no longer end up in logs.** A connection error logged the full
  request URL including `api_key=`. Credential query values are now masked in
  every provider's HTTP log lines and error messages.
- **No more subtitles from the wrong season.** When OpenSubtitles had nothing
  for a later season, Sublarr searched the same episode number in season 1 and
  could save that (Kim Possible S03E06 got S01E06). The season-1 fallback now
  only runs for anime numbered absolutely, and results that name another
  season are dropped.
- **Our own request limit no longer counts as a failed download.** A download
  that found the shared per-provider window full was booked as a provider
  failure; it now waits briefly for a slot and is otherwise recorded as
  skipped.
- **Searches no longer wait for the foreign-track cleanup.** Removing
  unwanted subtitle tracks from a video after a download ran inside the search
  and could wait up to an hour for the media I/O slot, so scheduled searches
  timed out (items took up to 5 642 s instead of 158 s). The cleanup now runs
  in the automation queue shortly afterwards.
- **Our own search limits no longer push an episode into a month-long wait.**
  When every provider that failed to answer was unavailable only because of
  Sublarr's own daily budget, request window or a cooling API key — never a
  real provider fault — the search still climbed the same escalating backoff
  as a genuine failure, toward a 30-day retry (about 1 830 items on the
  reference install after one run). Such a search now gets a fixed 6-hour
  retry instead, and does not count against the item's error history. A
  provider's own HTTP 429 still escalates the backoff as before.
- **A foreign-track cleanup that fails is retried, not given up on.** A
  cleanup that hit a busy media I/O slot or a remux error was booked done
  like a successful one, so the video kept its unwanted tracks for good. Such
  a failure now goes through the normal retry backoff, and a video whose
  cleanup failed permanently is retried again the next time a subtitle is
  downloaded for it.
- **The media server hears about a foreign-track strip.** Since the cleanup
  moved into the automation queue (previous entry), the only refresh sent to
  Emby, Jellyfin or Plex was the one at save time, which ran before the
  queued strip — so a container rewritten minutes later was never announced.
  The queue drain now sends its own refresh once the strip is done.
- **One slow provider can no longer take a scheduled job out of service.** When
  a provider answered a subtitle download with a temporary error *and* a
  `Retry-After` header, Sublarr sat out that header inside the request — up to
  fifteen minutes per attempt, with nothing in the log to show for it, and out
  of reach of the stop request a job sends when its time is up. One SubDL
  download stalled a wanted search for 42 minutes that way, and the run was
  then reported as one that had refused to stop. Such a wait is now capped at a
  few seconds; a provider asking for longer gets a failed attempt instead,
  which its circuit breaker and rate-limit budget already know how to handle.
  The same cap applies to outgoing webhooks, where a target's `Retry-After`
  could tie up one of the four dispatcher threads for an hour.
- **A provider is only "back" when something really changed.** Saving provider
  settings put up to 200 given-up items back in the search queue whenever a
  provider key appeared in the request — including a save that switched a
  provider *off*, or one that resent an unchanged value. Those items then
  searched every enabled provider, so testing one provider spent another
  provider's daily quota on items that had nothing to do with it. The retry
  now happens only when a provider is genuinely added or given a new
  credential, and it can be switched off on its own (**Revive on provider
  change**) without also disabling the age-based revival, which shares the
  same per-run cap (#214).
- **The provider editor says when its credential field is not the one used.**
  Once a provider has entries in its API keys list, searches read the key from
  there and ignore the field further up — so replacing a key in the wrong
  place saved successfully, showed the new value, and changed nothing. A note
  under the field now says which one counts (#213).
- **A pack whose episode range cannot be read no longer drops out silently.**
  AnimeTosho releases covering a range of episodes are matched against that
  range; when the range came back in an unexpected shape the comparison raised,
  the entry was discarded, and nothing recorded that it had been skipped.
- **A restored database no longer reports as the install it came from.** The
  anonymous usage-statistics id travelled inside the backup, so restoring one
  onto a second instance made both report as the same install — they
  overwrote each other, and the published totals counted one where there were
  two. A restored instance now gets its own id. The opt-in choice itself is
  kept.
- **AnimeTosho downloads from its third storage host.** An index hit hands out
  whichever storage host it likes, and `storage.animetosho.net` was missing
  from the provider's download allowlist, so every result served from there
  was rejected at the last step — 81 downloads in 24 hours on one library,
  while results hosted elsewhere kept working and the provider looked healthy
  in every count.
- **One lost database connection costs one subtitle, not the whole run.** After
  a failed write the database session stays blocked until it is reset, and
  nothing reset it: a single dropped connection turned into an identical
  failure for every remaining item of that run — 98 of them on one library,
  none of them recorded anywhere, after a backup tool restarted the database
  under a running search. The failure is now cleared before the item is booked,
  so the next item starts clean.
- **A library scan no longer stalls behind the foreign-track sweep.** Reading a
  video's track list waits for the same slot the sweep's remux holds, and it
  waited up to an hour for it. Behind a long remux every file of the scan
  queued on that slot, so the scan spent its entire run waiting and was then
  reported as a run that refused to stop. Such a read now gives up after a few
  seconds and the scan carries on; files it could not read are left as they
  were rather than recorded as having no subtitles.
- **Smaller fixes.** The provider health board no longer calls a provider with
  a key saved in Settings blocked (#207 follow-up). Automation tasks that fail
  the same way every time are given up after ten attempts. A scheduled job that
  is stopped no longer waits up to an hour for the media I/O slot. An
  OpenSubtitles install without a user login no longer logs a failed tier
  detection on every start, and a scheduled run cut off by a restart no longer
  shows the downtime as its run time.

### Security
- **A subtitle the sanitizer cannot read is refused, not passed through.**
  When parsing a downloaded or uploaded ASS, SRT or VTT file for sanitization
  failed, the original was returned unchanged — so exactly the files the
  sanitizer could not inspect reached the library unsanitized. Such a download
  is now rejected like one that fails the format check, and an upload or
  combine answers 422.
- **Secrets no longer reach the logs or the support bundle.** Every configured
  secret (API keys, provider passwords, database and Redis passwords, the
  API keys inside Sonarr/Radarr instance lists, notification URLs) is
  replaced before a log line is written — in the log file, the live log
  stream and the log viewer — and a pattern layer additionally catches
  database URLs with passwords, `Bearer` tokens, Discord/Slack/Telegram
  webhook tokens and `password=`/`token=`/`pin=` values of any length.
  Before, only long key-shaped values were caught.
- **The support bundle's config snapshot is now an allow-list.** Only
  settings known to be harmless are included in clear; everything else
  (usernames, URLs with internal addresses, paths) is masked, including any
  setting added in the future.

### Changed
- **Support bundle** — built as a stream with a 50 MB cap on the included
  logs, limited to 6 downloads per minute, and it works for users signed in
  through a reverse proxy. It now also contains the database migration
  state, recent scheduler runs, each provider's real circuit state, queue
  sizes, the foreign-track sweep state and track policy, tool versions, and
  the last 500 warnings and errors as their own file. The wanted and
  translation statistics in the report, which always read "unavailable",
  are filled again.
- **Quieter log** — the message "Found preferred source subtitle", which made
  up more than half of all log lines on a large library, is now debug-only,
  and a provider that answers a download with an error is logged as a
  warning, not an application error. The log therefore reaches back about
  twice as far.
- **Log viewer** — the category filters (providers, translation, auth …)
  now actually hide what they name, and JSON-format logs are coloured and
  filtered correctly. Log rotation changes apply immediately.
- **Sweep pace is configurable** — the foreign-track cleanup card has an
  "Automatic sweep" section: on/off, schedule (every 6 hours, hourly, only at
  night 01:00–06:59, or a custom scheduler trigger), time budget per run
  (5–60 minutes), backup retention, progress and a "Run now" button. Cron
  schedules now carry a time zone, so a night schedule runs at local night
  time instead of UTC; the scheduler page keeps and shows the zone.
- **"Delete the original right after a verified rewrite" works again**, as a
  new setting that has to be ticked anew (see the upgrade notes). The old
  option had silently stopped doing anything since the sweep took over
  manual runs. The sweep now honours the new one: after a rewrite it compares the new
  file with the original — every video and audio stream kept, and exactly
  the subtitles the settings keep, nothing more and nothing less — and only
  then deletes the original instead of keeping it in the trash for the
  backup retention. The check compares every kept subtitle track with the
  original — language, codec, title, forced and hearing-impaired flags — so a
  rewrite that kept a different track of the right language never costs the
  original; it reads both files with ffprobe, fresh. Anything that does not
  verify keeps the backup. The sweep also tells the media servers about the
  files it rewrote, collected at the end of each run (at most one library
  refresh per server per run).
- **Track cleanup on the statistics page** — the foreign-track sweep now
  records each run in the cleanup history (files cleaned, tracks removed,
  space freed), so it shows in the Cleanup tab's disk-space view, and the
  statistics page has a new "Track cleanup" section with the totals and the
  sweep's current phase.
- **Foreign-track sweep is much faster on tied tracks.** When two tracks of
  one language rank the same, the one with more subtitle lines wins. That
  count used to read the whole video file (5 minutes for one 44 GB remux);
  it now comes from the statistics mkvmerge stores in every MKV, and only
  files without them have the first 5 minutes counted.
- **Foreign-track sweep** — logs when it starts walking the library, its
  progress and when it finishes, and why it paused.

### Upgrade notes
- **Database migration `wq1_refund_unanswered` rewrites rows in
  `wanted_items`.** It runs once on first start, also on databases created
  without Alembic. For items with status `wanted` whose last outcome is
  `no_result` or `no_result_slow`, it:
  - lowers `search_count` above the configured maximum search attempts to that
    maximum;
  - gives back one attempt where the item's last decision log shows that no
    provider answered;
  - moves items that fall below the maximum from slow-mode back to normal
    retries;
  - reschedules every changed item across the next 7 days, so expect more
    searches than usual in the first week.
  Nothing is deleted. It cannot be undone — the old counts are not kept.
  Back up the database first if you want them. Measured on the RC
  prod-mirror: 3 187 of 9 041 wanted items changed.
  Downgrading below this revision and upgrading again refunds one more
  attempt per unanswered item, because the migration does not record which
  items it already changed.
- **Database migration `tvp1_track_variant_policy` changes the schema only.**
  It adds empty, nullable columns `cleanup_track_variant_mode`,
  `cleanup_keep_forced`, `cleanup_keep_sdh` and `cleanup_sidecar_policy` to
  `series_settings` and `movie_settings`, `track_verdicts` to
  `foreign_track_scan` and `radarr_movie_id` to
  `subtitle_automation_queue`, and creates the new, empty table
  `sidecar_origins`. It rewrites and deletes nothing; empty override columns
  mean "use the global setting".
- **Movie downloads now use the movie's own language profile for the
  foreign-track cleanup.** Which languages the cleanup after a movie download
  keeps used to come from the default language profile; it now comes from the
  movie's language profile, as it already did for series. If a movie has a
  profile other than the default, check its target languages before relying
  on the cleanup.
- **Subtitles synced before this release count as unknown origin for the
  sidecar policy.** Their sync rewrote them after the download was
  recorded, and older versions kept no record of that. Under *Drop if a real
  sidecar covers the language* such a video keeps its embedded track (the
  safe side) until the subtitle is downloaded again. Syncs from this release
  on are tracked.
- **A "delete the original after a verified rewrite" tick from an earlier
  1.15.0 RC is not carried over.** That box had no effect before; the sweep
  now reads a new setting, so an automatic update never starts deleting
  originals on its own. The foreign-track card says so where the box was
  ticked — tick it again only if you want originals deleted right after a
  verified rewrite instead of kept in the trash for the backup retention.
- **`POST /api/v1/tools/diff/apply` now requires `last_modified`** (the value
  `GET /api/v1/tools/content` returns) and answers 409 when the file changed
  since. Scripts calling it directly must send it; the web UI already does.
- **The foreign-track sweep drops out-of-scope files from its worklist on its
  first run.** If the cleanup rule's include/exclude paths or the size limit
  were changed on an earlier 1.15.0 RC, files outside the scope may still sit
  in the worklist as "affected"; they leave it as the sweep reaches them, and
  a change of scope from now on starts a fresh library walk. Nothing on disk
  is touched by this.
- tvsubtitles.net no longer resolves; disable the provider if you had it on.
- The per-file language list in the foreign-track sweep preview may mix raw
  container tags and normalised codes for files probed before this release,
  until the next rescan.

## [1.14.5] - 2026-09-24

### Fixed
- **Embedded subtitles are no longer "extracted" over and over.** When an
  episode already had a German or English SRT next to it and the video also
  carried the same language as an embedded SRT track, Sublarr treated the
  embedded track as still to be extracted. The extraction found the file
  already there, wrote nothing and reported success, and the next library scan
  queued it again — on the reference install about 2 000 episodes, 2 500 times
  a day, and none of them was ever searched for a better subtitle. An embedded
  track now only counts when it adds something (an ASS next to an SRT, or any
  track where no subtitle exists), and these episodes become ordinary upgrade
  candidates.
- **An upgrade replaces the subtitle it upgrades, whatever it is called.** A
  subtitle saved under an old-style name (`.ger.srt`, `.eng.srt`) was not
  recognised as the existing one: it was never considered for an upgrade, and
  a new download landed next to it as a second subtitle in the same language.
  The upgrade now scores, protects and backs up the file that is actually
  there, and removes it when the better one arrives.
- **A real subtitle is never replaced by a machine translation.** When no
  better target-language ASS was found for an episode that already has a real
  subtitle, the search went on into the translation steps and could add a
  machine translation next to it (116 files on the reference install). An
  upgrade now only ever happens through a genuine subtitle from a provider.
- **A SubSource key entered in Settings is actually used (#207).** The key
  passed the connection test but every real search skipped SubSource with "no
  usable key in pool", because only keys in the provider's key pool were used
  and nothing put the Settings key there. A provider without any pool keys now
  searches with the key from Settings, and SubSource has a key pool editor like
  the other key providers.

### Upgrade notes
- No database migration in this release.
- On the next full library scan, episodes that were stuck in the extraction
  loop become upgrade candidates and are searched for a better (ASS) subtitle
  over the following days, within the usual provider limits.

## [1.14.4] - 2026-09-17

### Fixed
- **"Cleanup sidecars" on the Wanted page no longer deletes wanted
  subtitles.** With more than one target language for an episode (for example
  German and English), the cleanup decided per wanted item: the German item
  deleted the English subtitle and the English item the German one, both
  permanently. It now decides once per video against every language wanted
  for it and moves removed files to the trash. File names with square
  brackets (`[Group] Show.S01E03.mkv`) are no longer skipped, and a name part
  that is not a language code is left alone. A target like `zh-hans` also keeps
  generically tagged Chinese, and two same-named subtitles from different
  season folders no longer overwrite each other in the trash.
- **Extracted subtitles are readable by your media server again.** Every
  embedded track Sublarr extracted, every subtitle repaired right after
  extraction and every edit applied from the diff view was written with mode
  `0600`, so Emby, Jellyfin or Plex running as another user could not open it.
  On libraries with POSIX ACLs the ACL was cancelled as well. The subtitle-health
  fixer that rewrites a video had the same defect for the video file. All of
  them now write world-readable files like the rest of Sublarr, and a remuxed
  video keeps the mode it had.
- **A crash no longer leaves temp files in your library.** A process killed
  while writing a subtitle (container stop, host shutdown) left an empty
  `tmpXXXXXXXX.srt` next to the episode for good. Temp files now carry a
  hidden `.sublarr-` prefix and stale ones are removed the next time
  Sublarr writes into that folder, including empty leftovers of older
  versions.
- **No more second German or English subtitle under `.ger` / `.eng`.** Manual
  track extraction (single and whole series) and manual upload still named
  files after the raw container code, so `.ger.srt` appeared next to
  `.de.srt`, and an upload as `ger` slipped past the "already exists" check.
  All writers now use the canonical code, and series extraction also
  recognises a sidecar under its old raw-code name.
- **An `.ass` subtitle stops the same `.srt` from being extracted every
  day.** With an `.ass` for a language next to the video, each pass extracted
  the embedded text track as `.srt` anyway and the "keep ASS" cleanup rule
  removed it the next morning. The `.ass` now counts as coverage, also under
  `.ger.ass` or `.deu.ass`; a forced-only `.ass` does not.
- **An empty subtitle file never replaces a working one.** The "keep ASS"
  cleanup rule only compared formats, so an empty or header-only `.de.ass`
  next to a valid `.de.srt` sent the working subtitle to the trash — and the
  next extraction wrote it again, for the rule to remove again. A file now
  counts as an upgrade only when it holds at least one subtitle line, and a
  file that cannot be read counts for nothing.
- **Two videos of the same name keep both remux backups.** The backup name
  carried whole seconds only, so two episodes called the same thing in
  different season folders, remuxed within the same second, wrote onto each
  other's backup and one original was left without one.
- **Cleanup rules leave the subtitle trash alone.** The nightly rules and the
  orphan scan walked `.sublarr_trash`, treated trashed files as live ones and
  could move them out of their batch, which breaks restoring it.
- **A restore happens completely and is reported truthfully, or not at all.**
  A SQLite restore swapped the database file under open connections and
  reported success while the old data stayed and later queries failed with
  "disk I/O error". A corrupt PostgreSQL dump was reported as restored.
  SQLite restores now copy into the live database through SQLite's backup
  API, which stays correct while other parts of Sublarr hold connections.
  PostgreSQL restores run in one transaction that aborts on the first error
  and check the archive before changing anything. A full backup is checked
  as a whole first: a `config.json` or `manifest.json` that is not a JSON
  object is refused before anything changes, and `config.json` is applied
  only after the database succeeded. Settings are refreshed afterwards and a
  restore is refused while jobs are running. A PostgreSQL restore no longer
  waits on a lock held by its own request (it timed out after five minutes on
  a real database); when another connection holds a table for more than 30
  seconds it is cancelled with a clear message instead of stalling the app, and
  a locked jobs table is answered within seconds instead of blocking the
  request. Only one restore runs at a time, a failure after the database was
  replaced keeps the matching encryption key, and a SQLite restore gives up
  after a minute instead of waiting for a busy database forever.
- **A full backup can be restored whatever its size.** Every request body is
  capped at 16 MB, and the restore endpoint inherited that cap: a real
  library's full backup (64 MB on the reference install) was refused with
  "413 Request Entity Too Large". That endpoint now has its own limit, and the
  archive is streamed from disk instead of being held in memory.
- **The batch action bar stays on screen on phones and tablets.** After
  "select all" on the Wanted page actions were off screen at phone and tablet
  width; below 1024 px the bar now wraps across the screen.
- **Subtitle automation stops when it is asked to, instead of running for
  hours.** The per-line quality check never looked at the stop request, so a
  tick that was told to wind down kept calling the translation model once per
  subtitle line — on the reference install one run continued for 2 hours and
  18 minutes past its stop request. Worse, the job was then considered free
  again while that work was still running, so the next run started alongside
  it: three automation runs ended up competing for one translation backend at
  the same time, and the history showed none of it. A run that will not wind
  down now keeps the job occupied, and later runs are recorded as skipped
  until it is really finished.
- **Sublarr no longer tries to translate subtitle graphics.** Drawings in ASS
  subtitles (shapes, masks, logos) are coordinates, not language, but they
  were sent to the translation model like dialogue and then retried for poor
  quality — 15 % of all quality retries on the reference install over three
  days, none of which could ever succeed.
- **A caption next to a drawing keeps its whole sentence.** When one subtitle
  event held both a drawing and dialogue, the coordinates travelled through
  the translation model together with the text; the formatting tags were then
  placed back inside the translated sentence and the safety filter cut
  everything before them away. "Guten Morgen." was saved as " Morgen.". Only
  the dialogue is translated now, and the drawing is carried around it
  untouched. A caption whose line starts with a line break is no longer skipped
  either.
- **Subtitle lines are no longer deleted by the safety filter.** The filter
  that removes drawing overlays read the drawing tags differently from the rest
  of Sublarr: a capitalised tag, or one that switched drawing off again in the
  same place, made it treat ordinary dialogue as part of a drawing and remove
  it. The subtitle was saved with that line empty and the job still reported
  success. Both now read the tags the way the renderer does, and a malformed
  tag no longer costs the whole file its translation.
- **Unusually written tags no longer hide dialogue.** Captions such as
  `{\p1(0)}Good morning.` or a drawing tag inside an unknown or timed tag
  render as normal text, but Sublarr took them for drawings: the line was
  skipped, and in a file with other dialogue the saved translation lost it
  while reporting success. A file made only of such lines was even marked as
  having no dialogue and never retried. Translation and safety filter now read
  these tags with one shared parser, checked against 783 renderer references.
  When a drawing is removed, colour and position tags inside it are kept, so
  the caption after it stays red or at the top where it belongs. A line the
  parser cannot read safely is left in the source language and listed as
  untranslated instead of being guessed.
- **A single bad model answer costs one line, not the file.** If the model
  answers a line with new formatting codes, that line stays in the source
  language and is reported, and the rest of the file is saved translated.
  Line breaks the model spells differently (`\n` or a real line break instead
  of `\N`) are corrected, as before.
- **A dead translation backend no longer costs one timeout per subtitle
  line.** The quality check consulted the backend's failure protection but
  never reported to it, so the protection could neither trip nor recover and
  every line waited for the full request timeout. It now reports connection
  failures, and stops asking once the backend is known to be down.
- **Two parallel remux jobs no longer overwrite each other's backup.** Videos
  with the same file name in different season folders could claim the same
  backup name at the same time, leaving one original without a recovery copy.

- **A subtitle that kept some English lines now says so.** When one subtitle
  event holds dialogue on both sides of a graphic, the line is left in the
  source language — putting one translated string back around the graphic
  cannot be done reliably. That was only mentioned in the log, while the job
  reported plain success. The result now carries the affected lines, the log
  says it as a warning, and "Why this subtitle?" lists them with their
  timestamps so you can find them in your player.
- **Repeated lines no longer pay for a second opinion.** The quality check asks
  the translation model to rate every line of a file. Lines served from the
  translation memory were rated again on every reuse, so a file whose text
  Sublarr had already seen and judged still cost one model request per line —
  several hundred for a long episode, producing no new translation. The
  memory now stores the check's verdict along with the text, and a line that
  carries one is not re-rated. Entries written before this release are rated
  once more and then carry theirs.

- **A subtitle track without dialogue is no longer retried ten times.** Anime
  releases often ship a signs-and-songs track: karaoke for the opening, typeset
  signs, and no spoken lines. Sublarr recognised that correctly and reported
  "no dialog lines", but booked it as a failure and kept trying — up to ten
  attempts for an answer that cannot change. It is now recorded once, as what
  it is. A translation that failed because a backend was down still gets its
  retries.

### Changed
- **In-app backups of PostgreSQL 15, 16 and 17 can be restored.** The image
  shipped only the PostgreSQL 17 client, whose dumps a PostgreSQL 16 server
  cannot restore. It now ships clients 15, 16 and 17 and uses the one matching
  your server.

### Upgrade notes
- One schema migration, `tm5_quality_score`: it adds an empty, nullable
  `quality_score` column to `translation_memory`. No existing row is rewritten
  or deleted; each memory entry gets its score the next time it is used.
- Subtitles written with the wrong mode before this release keep it. To fix
  them, run on the host (adjust the media path):
  `find /path/to/media \( -name '*.srt' -o -name '*.ass' -o -name '*.ssa' -o -name '*.vtt' \) -perm 600 -exec chmod 644 {} +`
- Existing `.ger`/`.eng`/`.deu` duplicates are not removed automatically:
  they can differ from the `.de`/`.en` file, and a track extracted by series
  extraction is no longer inside the video.

## [1.14.3] - 2026-09-16

### Fixed
- **Duplicate detection no longer mistakes another episode's subtitle for this
  one.** A downloaded subtitle that was byte-identical to a sidecar of a
  different episode in the same season folder was treated as a duplicate: the
  wanted item was removed and the episode stayed without a subtitle. A
  duplicate now has to belong to the same episode; when a filename cannot be
  parsed, the subtitle is saved instead of skipped.
- **Replacing a machine translation never leaves an episode worse off.**
  Approving a pending original (or `auto_replace`) trashed the machine
  translation before the original was downloaded, so a failed download left
  the episode with no subtitle while the approval still reported success.
  Machine translations in another format than the original (an `.srt`
  translation next to an `.ass` original) were not removed at all. The
  translation is now set aside and restored unless an original actually
  landed on disk, every recorded translation format is retired, and a failed
  approval keeps the pending entry and says the translation was kept.
- **Ollama translations now go in the direction that was asked for.** Every
  Ollama and OpenAI-compatible request told the model to translate "from
  English to German",
  whatever the job wanted: the prompt was built from the global languages and
  the chat system prompt was hard-coded to German. A German subtitle sent for
  an English target came back as reworded German and was saved as `.en.srt` —
  on the reference install 39 of 40 sampled English machine translations were
  German, and 70 049 German lines were cached as English translations. Prompts
  and the system prompt now name the requested languages; German targets keep
  the exact prompt the anime fine-tunes were trained on.
- **A machine translation is never used as a translation source.** The
  German machine translation next to an episode was fed back in as the
  "German original" for its English subtitle. Sources recorded as machine
  translations are now skipped; a genuine subtitle that later replaced one
  counts as genuine again.
- **Embedded subtitle tracks count in standalone mode (#36).** With
  "use embedded subtitles" on, an embedded target-language track did not
  satisfy the language profile for watched folders, so the file was searched
  at providers anyway. The standalone scanner now reads embedded tracks like
  the Sonarr/Radarr scanner and drops wanted entries they already satisfy.
- **Forced and "Signs & Songs" tracks no longer count as full subtitles.** An
  embedded target-language track marked forced, or titled signs/songs/forced,
  satisfied the language for every scanner, which stopped the search for the
  dialogue subtitle. Only full tracks count now; episodes that only have such a
  track become wanted again on the next scan.
- **Data cleanups reach databases created without migration tracking.** A
  database first created by Sublarr itself (common for SQLite installs) has no
  migration history, so data migrations never ran on it — including this
  release's translation-memory cleanup, which left German entries serving
  English targets after the prompt fix. Such databases now receive every data
  migration once at startup (`tm1_strip_breaks`, `tm2_drop_same_lang`,
  `tm3_strip_soft`, `tm4_wrong_direction`), recorded in a new
  `untracked_data_repairs` table so none of them runs twice.
- **The episode list shows embedded tracks (#35).** An episode covered by an
  embedded target-language track was listed as "No subtitle found". Series
  pages now read embedded tracks from the probe cache — without probing files
  on every page load — and show them as embedded.

- **Pages and health checks no longer stall behind open browser tabs.** The
  web UI keeps Socket.IO polling requests open for up to 25 seconds, and the
  server had four request threads: four open connections left none for
  anything else, so even `/health` could wait 24 seconds. The server now runs
  100 threads (still one process); the same situation answers in milliseconds.
- **Radarr movies: subtitle list, upload and missing count.** The movie
  subtitle list, upload and combine only knew standalone movies and answered
  404 for Radarr movies, and the movie page reported no missing subtitles and
  the movie folder instead of the video file. Radarr movies are resolved to
  their video file now (paths must lie under a configured media folder).
- **Standalone: an SRT satisfies the language when upgrades are off.** With
  "upgrade SRT to ASS" disabled, an existing or embedded SRT now counts as
  done in standalone mode, as it already did with Sonarr/Radarr.
- **Page size is validated.** Values outside 10–200 are rejected instead of
  saved.
- **Phone layout.** Library and Wanted no longer overflow sideways at phone
  widths, and the Wanted table keeps a usable height.
- **Worker health.** The optional RQ worker container reported "unhealthy"
  although it worked; it now has its own healthcheck (Redis, process,
  heartbeat) in `docker-compose.redis.yml`.

### Added
- **Approve pending originals in bulk.** The "Pending originals" dialog has a
  selection column with "select all" and an "Approve selected" action. The
  originals install one after another in the background — each exactly like
  a single approval, so one that is not available keeps its machine
  translation — and the dialog shows the progress. The dialog is wider and no
  longer scrolls sideways.

### Changed
- Removed an unused second Ollama translation client that code-intelligence
  tools mistook for the live prompt builder (#29).

### Upgrade notes

**Back up your database before upgrading** if you translate with Ollama or an
OpenAI-compatible backend.
This release runs one migration that deletes data. On databases without
migration history (created by Sublarr itself, typical for SQLite) it also runs
the three earlier translation-memory cleanups once, listed below the table:

| Revision | What it does |
|---|---|
| `tm4_wrong_direction` | Deletes translation-memory entries from the Ollama and OpenAI-compatible backends whose target language differs from the configured target language. They hold text in the wrong language and would be served again on every cache hit. Other backends and entries for the configured target are kept. Nothing but cache entries is lost; affected lines are translated again. |

On such databases, `tm1_strip_breaks` and `tm3_strip_soft` rewrite memory
entries (they remove line breaks the source never had) and `tm2_drop_same_lang`
deletes entries whose source and target language are equal — the same cleanups
Alembic-managed installs received in 1.13.4 and 1.14.0.

If your compose file sets its own `command:` for the Sublarr service, it
overrides the image default: set `--threads 100` there as well, or open
browser tabs can still stall requests. If you run the RQ worker from your own
compose file, give it the healthcheck from `docker-compose.redis.yml`
(`python worker_health.py`).

Subtitle files that were already written in the wrong language are **not**
changed automatically. List them with a dry run, then apply:

```bash
docker exec -it sublarr gosu sublarr python -m scripts.repair_wrong_direction_mt
docker exec -it sublarr gosu sublarr python -m scripts.repair_wrong_direction_mt --apply
```

`gosu sublarr` runs it as the app user; a plain `docker exec` runs as root and
would leave a trash folder the app cannot restore from.

A file is only touched when Sublarr recorded it as its own machine
translation, it is labelled with another language than the configured
target, and its content is detected as the configured target language. It
is moved to the recoverable trash and the episode is searched again. The
command only recognises English and German content and refuses to run for
other target languages. It starts without background jobs, so it is safe to
run next to the running container.

## [1.14.2] - 2026-09-15

### Security
- **Development databases are excluded from Docker images.** Root-only ignore
  patterns allowed a local SQLite database containing two development-instance
  credentials to enter published images. Recursive exclusions now cover
  databases, SQLite sidecars, local runtime state, tests and coverage reports.
  An independent source audit fails the build if these artifacts reappear,
  including SQLite databases renamed without their usual extension. The
  runtime image copies only audited sources, so no earlier runtime layer can
  retain a rejected database. Previously published images remain affected;
  removing the file from a new build does not revoke exposed credentials.

### Fixed
- **Local Python environments stay out of Docker images.** The build context
  now excludes `venv` and `.venv` directories at every depth, preventing local
  development packages and Windows executables from entering Linux images.
- **AnimeTosho rejects subtitles for a different series or episode (#210).**
  Original Bleach S02E01 (absolute 21) could receive highly ranked TYBW
  S17E21 subtitles. Matching now checks the complete parsed series title,
  including sequel suffixes, and keeps season numbering separate from
  absolute numbering. Contradictory titles are rejected even when the feed
  carries a matching AniDB id. Batch releases yield only attachments from
  the requested episode's file. The feed's `eid` parameter now receives an
  actual AniDB episode id when available, rather than an absolute number.
- **SubSource uses its documented authenticated API v1 (#207).** Search now
  resolves a movie or series before listing subtitles; downloads use numeric
  subtitle ids and return ZIP archives. Configure the new API Key field in
  Settings > Providers. Failed endpoints and invalid response shapes reach
  provider health tracking instead of being recorded as empty searches.
  Season-pack downloads select the requested episode. Contract tests use the
  official API examples; a successful live search/download with a valid key
  still needs verification.
- **Skipped foreign-track sweeps explain why they did not run.** The job logs
  whether its separate enable switch is off or no enabled foreign-tracks rule
  exists. The automatic cleanup default does not enable the library sweep.
- **The wanted scan stops repeating its full rescan.** Every sixth scan is a
  full rescan and the rest are incremental, but the counter driving that
  rotation only advanced on a scan that finished clean — and a scan asked to
  stop when it runs out of time does not count as clean. So a full scan that
  overran left the counter where it was, the next scan was full as well,
  overran as well, and the scanner never came back out. One installation sat
  in that loop for four days: eleven of twelve scans ran full against a
  one-in-six cadence, rewriting some 11 800 rows every six hours instead of
  every thirty-six. The rotation now advances when a scan runs out of time. A
  source that actually failed still freezes it, and the watermark that decides
  what an incremental pass asks for keeps its guard in both cases, so nothing
  goes unscanned.
- **A search no longer answers with another title's subtitles.** The cache key
  was built from the file path, languages, format and a few settings, but not
  from what was being looked for. A caller that passes a file path was never
  affected — the path identifies the episode on its own — but the search API
  allows a bare title, and two such searches within the cache lifetime
  returned each other's results. Measured before the fix, a search for one
  series, a different season of it, and two films sharing a name all produced
  the same key. Title, year, season, episode and the external ids now
  partition the cache.
- **Fixing a provider has retroactive effect again.** Items that burned their
  search attempts while a provider was broken are meant to return to the queue
  when that provider becomes usable, which is what makes repairing one worth
  anything for a backlog. The call that did it had been unreachable since it
  was written: a local variable shadowed the helper it needed, so it raised on
  every provider change and a catch-all logged a warning nobody reads. The
  set it releases is narrower than it first looks: an item carrying the
  slow-mode marker and a retry window has not given up and is left alone, so
  on one installation of 3 466 items at the attempt cap exactly 9 were
  actually parked. Nine that had been waiting since August, and would have
  waited for ever.

### Upgrade notes
- SubSource now requires an API key from https://subsource.net/api-docs.
  Save it in Settings > Providers > SubSource and enable SubSource in the
  provider list. SubScene is a different provider. Historical non-numeric
  SubSource ids require a fresh search before they can be downloaded again.
- AnimeTosho matching rejects unverified title aliases and ambiguous batch
  attachments. This may reduce results whose names do not establish the
  requested series and episode.
- No database migration is required for these RC.2/RC.3 changes.

## [1.14.1] - 2026-09-14

### Fixed
- **An episode no longer fails for ever because one single line is left to
  translate.** Only the lines that are not already in the translation memory
  are sent to the model, and a batch that fails is halved and retried — which
  bottoms out at one line, and a single line cannot be halved again. So a file
  whose memory already holds all but one of its lines stood or fell on that one
  line, and fell again on every daily retry. It fell reliably, because a
  one-line request handed the model a bare subtitle fragment with no marker of
  any kind after a long block of instructions; the model did not read it as
  input and answered with an invented batch of ten, twenty or a hundred lines.
  The strict retry could not help while it repeated the same shape more loudly.
  It now changes the shape instead, and a one-line request that failed is asked
  again the way a batch is asked. Measured against both deployed models, the
  line that exposed this went from never succeeding to always succeeding, and
  end-to-end the whole path answers correctly on every run. The quieter half of
  the same defect mattered more: a one-line answer that happened to have the
  right shape but no relation to the input passed every check and was written
  into both the subtitle and the memory.
- **The manual search respects the profile it was already half-respecting.**
  Interactive search applied a profile's scoring preset and ignored that same
  profile's provider list, three lines apart. A profile limited to one
  provider still queried two dozen — one report describes a 33-second search
  returning partial results — and a subtitle from an excluded provider could
  be downloaded into the library with nothing having been decided. The list
  now applies by default, and widening past it is a labelled checkbox in the
  search dialog rather than the silent default. When a restricted search finds
  nothing, the dialog offers to widen instead of leaving you guessing.
- **A provider that needs no account is no longer gated as if it did.** The
  check for "can this provider search without a key pool row" refused as soon
  as any configuration field was marked required — and for a local custom API
  endpoint that field is its base URL, while its API key is explicitly
  optional. The provider was skipped from every search with advice to add a
  pool row, which cannot be followed when there is no credential to put in
  one. A required field now only gates when it actually carries a credential.
  Measured across the registry, exactly two providers change, and both
  required a URL and nothing else.
- **The health page and the provider list agree on what "degraded" means.**
  The health overview computed its own verdict — breaker open, auto-disabled,
  or a poor hit rate — while everything else asked the classifier written for
  it. Both were right under their own rule, which is how one install could
  report six unhealthy providers and a degraded count of zero at the same
  time. The overview now asks the same classifier, which also closes a gap it
  had: a provider failing call after call without tripping its breaker read as
  healthy on the page meant to surface exactly that. Providers nothing has
  asked yet are counted separately, since an install that has not searched
  says nothing about whether its providers work.
- **An embedded track that is already in the target language is no longer fed
  to the translator.** The SRT→ASS upgrade picked the best embedded ASS track
  without looking at its language and passed no source language at all, so the
  flow fell back to the globally configured one. On an English-target item
  with an untagged English track that made a request to translate English into
  English, which the same-language guard refused — at the bottom of the stack,
  after the whole file had been loaded. Nothing was written and no translation
  memory was polluted; it cost a wasted load and an exception in the log each
  time. The upgrade path now applies the rule the full pipeline already had:
  such a track wants extraction, not a round-trip. Found by the long-term
  watch, six occurrences in 40 hours.
- **The SRT fallback is no longer skipped on a mixed library.** When steps 1
  and 2 found no ASS candidate, the SRT stage was skipped on the reasoning
  that "providers likely have nothing" — which holds while ASS availability is
  a fair proxy for subtitle availability. On an anime library it is; on a
  live-action one it is backwards, since SRT is the norm and ASS the
  exception. The two settings never knew about each other, so an install
  running `wanted_anime_only = False` skipped the SRT stage 974 times out of
  974 and never ran it once, while a title with no ASS anywhere had an English
  SRT waiting at OpenSubtitles. The skip now requires the assumption it rests
  on: an anime-only library. Nothing changes for the ASS-first configuration
  it was written for. Reported in #206 by @Svnow132.
- **Configuration that merely sounds like a secret is readable again.** The
  masking rule matched its sensitive words as substrings, and "map**pin**g"
  contains "pin" — so `path_mapping` came back as `***configured***`, and the
  boolean `anidb_fallback_to_mapping` came back as a string. Names are now
  matched on their own segments, and the two places that masked config share
  one rule instead of two copies. No value was ever lost: the write path
  already refused to store the mask.
- **A subtitle mapping the database refuses no longer takes the rest of the
  sync with it.** The first failed write left the session rolled back, so
  every later one died instantly on "This Session's transaction has been
  rolled back" — and because those failures were logged below the visible
  level and the summary counted only successes, a run that refused 10 129 of
  10 169 writes still announced "AniDB sync complete". Each failure now rolls
  the session back, is counted, and is reported; the first few are named
  outright.
- **The path-mapping editor is on the page the documentation points at.** The
  editor and its path test existed and were fully translated; the Connections
  page simply never rendered them. It is now a section of its own there.
- **AniDB absolute-order mapping works for series mapped by season range.**
  `anime-list.xml` states most season mappings as a range on the element
  itself — `<mapping anidbseason="1" tvdbseason="2" start="21" end="41"
  offset="-20"/>` — and those elements carry no text at all. The sync read
  only the explicit `anidb-tvdb` tokens in the text, so a series mapped that
  way produced no rows: the sync reported success, absolute order stayed
  enabled, and every search fell back to plain season/episode numbering.
  Measured against the live list: the old parser produced 1 241 mappings
  (the exact number in the reporter's log), the range expansion adds 8 888
  more across 83 series. Bleach S02E01 now resolves to AniDB absolute
  episode 21 as published. A backwards range, one wider than 1 000 episodes,
  or an offset that pushes the TVDB episode to zero is refused rather than
  written. Reported in #205.
- **Settings offers the documented way back into the onboarding wizard.** The
  docs pointed at Settings → General → Re-run onboarding; no settings page
  mentioned onboarding at all, and the wizard was reachable only by typing the
  `/onboarding` route by hand.
- **Completing onboarding through the API silences the first-run modal.** The
  modal reads `setup_wizard_completed` while onboarding writes
  `onboarding_completed` — two independent flags. The UI happens to call both
  endpoints, so anyone provisioning through the API got the setup dialog thrown
  back at a finished install on every fresh browser session.
- **The onboarding status counts the providers you actually have.** It tested
  three hardcoded API-key fields, so an install running on a custom API
  provider — or on any of the keyless ones — reported `has_providers: false`
  while `/api/v1/providers` listed the same provider as enabled. Both answers
  now come from the same place.
- **A failed profile save says what the server said.** Saving a profile under a
  name that already exists answers 409 with the offending name in the message,
  and the UI replaced all of it with a generic "could not save". The four
  profile actions now show the server's own text, falling back to the generic
  string only when the request never reached the API.
- **AnimeTosho searches an index that is still being fed.** animetosho.org
  stopped taking in new entries in May 2026, so every release published since
  was unreachable through this provider while the search still appeared to
  work — it was reading a frozen archive. Search now runs against
  animetosho.xyz. The move is not a domain swap: the new index shards its
  storage by an internal id that the attachment id does not yield, renamed the
  fields that carry language and format, and serves payloads from a separate
  host, so all three are handled. Subtitles downloaded before the move stay
  repairable. Reported in #208 by @KaramTNC.
- **TVsubtitles and Subf2m reach the addresses their sites actually serve.**
  Both had been requesting endpoints that no longer exist — TVsubtitles
  answered 404, Subf2m refused the request method with 405 — and because an
  HTTP error from a provider's own search endpoint counted as "no results",
  hundreds of searches read as an empty library rather than a broken provider.
  A provider-side failure is now reported as a failure. Beyond the URL,
  TVsubtitles had three further stale steps: its result markup, its episode
  addressing, and a wait page standing between the download link and the
  archive. Subf2m additionally hands its file to a signed CDN, which the
  download guard now knows about for that provider alone. The bundled second
  copy of TVsubtitles, which queried the same dead address and had never
  returned a result, is retired. Reported in #207 by @Svnow132.

## [1.14.0] - 2026-09-09

### Upgrade notes

**Back up your database before upgrading.** This release runs four
migrations, and three of them change data rather than schema:

| Revision | What it does |
|---|---|
| `tm2_drop_same_lang` | **Deletes rows.** Removes every `translation_memory` entry whose source and target language are equal — see the entry below for why they are damage, not cache. |
| `i198_reset_counters` | **Zeroes the four provider rate counters.** Pre-reset values are preserved in `provider_stats_pre_i198`; download history and `contribution_share` are untouched and stay comparable across the upgrade. |
| `i201_failure_kind` | Schema only — adds the classified failure column. |
| `tm3_strip_soft` | **Rewrites rows.** Removes soft line breaks from `translation_memory` entries whose source line had no break of either spelling — the same rule `tm1_strip_breaks` applied to hard breaks in 1.13.4, which is where the gap came from. Measured on one production install before the fix: 0 invented hard breaks left, 459 invented soft ones, still accumulating daily. Irreversible: the original output is not kept anywhere. |

Two things worth expecting rather than discovering:

- A provider needs **50 searches after the reset** before the
  delivers-nothing verdict may fire, so expect a quiet window before a
  genuinely dead provider is called out.
- `i198_reset_counters` deliberately leaves `consecutive_failures` alone,
  so a provider that was broken *before* the upgrade and is fixed *by* it
  can read `healthy: false, status_reason: "consecutive_failures"` on
  purely pre-fix history. It is cosmetic and clears itself the moment that
  provider completes one successful search — the dispatch path only skips
  auto-disabled providers, never on the streak. Reported by @Svnow132.

The same applies retroactively to **1.13.4**, whose `tm1_strip_breaks`
rewrote translation-memory rows in place: it was described in that
release's notes but not flagged as data-changing, which is the gap these
notes close.

### Added
- **One gate for disk-heavy media work.** After a reboot, a wanted search
  could start three multi-GB container remuxes within 200 ms of each other
  (foreign-track cleanup rewrites the whole file after every download)
  while the automation queue read entire movies for ffsubsync — 81.8 GB
  rewritten in an hour, the array at load 14, ffprobe calls timing out
  behind it. Remux, subtitle extraction, ffsubsync/alass and metadata
  probe batches now share one process-wide cap, **Parallel media
  processes** (Settings → Automation → Search & Scan, default 1). Search
  threads still query providers in parallel; only the disk-heavy step
  behind a download queues up. Inside the UI a caller waits ten seconds
  at most and then gets a clear "busy" instead of hanging. Exposed on
  `/metrics` as `sublarr_media_io_gate_in_use` / `_limit`.
- **Provider health finally reflects whether searches found anything.** A
  provider whose upstream domain no longer resolved in DNS reported a 100 %
  success rate across 1 666 searches and zero downloads, and the panel called
  it healthy the whole time. `successful_searches` — the numerator of the
  result rate, as its own migration says — was fed from "the call returned"
  rather than "the call produced candidates". The two are now recorded
  separately, because the same flag also drives the consecutive-failure count
  and therefore auto-disable: reusing it would have switched off healthy
  providers that legitimately found nothing for a query.

  On top of the honest number, a provider that has answered at least fifty
  searches and produced neither a result nor a download is no longer reported
  as "OK". A single hit or download, ever, clears it — that provider works and
  is merely selective.

  Existing installs get their four rate counters reset on upgrade, because
  otherwise the ratio would mix two meanings for months and the new verdict
  would clear itself immediately on historical data. The pre-reset values are
  preserved in `provider_stats_pre_i198`.

- **The panel says why a provider is unhealthy.** Every failure used to render
  as "Unreachable", so a provider that simply had no account configured looked
  like a network outage — and the fix was a form field, not a network. Nine
  explicit states now: working, auto-disabled, circuit open, repeated
  failures, credentials rejected, host unreachable, no credentials stored, not
  started, and delivers-nothing. "No credentials" is derived from the
  provider's own declared fields, so a required field left blank is named as
  what it is rather than counted as a failure.

  Failures are classified when they happen — a rejected key, a host that
  stopped resolving, a rate limit and a timeout are four different answers.
  The classification looks at the exception type first and its message second,
  because a DNS failure arrives wrapped in a generic connection error whose
  class name says nothing.

- **Which providers earn their place.** Working out which of two dozen enabled
  providers actually contribute meant reading container logs and querying the
  download table by hand. Each provider now shows its share of every subtitle
  downloaded, the overview sorts by it, and one that has searched plenty and
  never won is marked as contributing nothing. Deliberately separate from
  health: a provider that answers, offers candidates and never wins is working
  correctly — it is just not earning its slot, which has a different answer.

- **Wanted items that have given up are visible as such.** Exhausted items kept
  the status "wanted" and sat under the same badge as items still being
  retried, so a queue where two thirds had quietly stopped looked like a
  healthy backlog. The Wanted page now counts them separately, using the exact
  same rule the search itself applies to decide eligibility.

- **A bounded second chance for exhausted items.** Attempt exhaustion was
  permanent and provider-blind: an item that burned its attempts while a
  provider was broken stayed parked forever, and repairing that provider
  afterwards did nothing for it. Two triggers now revive them — a configurable
  number of days (off by default), and a provider becoming usable again, which
  gives fixing one retroactive effect. Both are capped per run so a large
  parked backlog returns in slices instead of flooding the next search cycle.

- **Sublarr can run under a path prefix.** The Base URL field in the settings
  has existed for a long time and did nothing: no route read it, no link used
  it, and `GET /config` did not even return it. It is wired now, following the
  convention of the applications Sublarr sits next to — Sublarr answers under
  the prefix itself, so a reverse proxy forwards the path unchanged
  (`proxy_pass http://host:5765;`, no trailing slash). The un-prefixed paths
  keep working on purpose: a wrong value in that field would otherwise lock you
  out of the page that fixes it. No restart is needed; the value takes effect
  as soon as it is saved.

  The bundle now uses relative asset URLs so one build serves any prefix, and
  the served `index.html` carries a matching `<base>` element — without it a
  reload on a deep route such as `/wanted/123` would look for the bundle under
  `/wanted/`. The same value reaches the app through `window.__SUBLARR_BASE__`,
  which the API client and the router read.

  Socket.IO decides the order of the two middlewares: `socketio.init_app` wraps
  the WSGI app itself, so the prefix has to come off the path before Socket.IO
  looks at it. Applied the other way round, the handshake fell through to the
  SPA catch-all and answered 200 with the page shell — which a websocket client
  cannot tell from a server that is not there.

### Fixed
- **A typeset-heavy ASS no longer takes the whole app down.** After saving a
  translated ASS, Sublarr sanitizes it, and the sanitizer looked for
  drawing-mode blocks (`{\p1}…{\p0}`) with a single pattern that was allowed to
  span the entire file. When a subtitle opens drawing mode but never closes it —
  ordinary for karaoke and sign typesetting, where the effect simply ends with
  the line — the search restarted at end-of-file for every opener. One
  production install hit a 25 MB translated ASS with 33 096 events, 24 073
  openers and not a single closer: the search ran for 29 minutes on that one
  file, and because it holds Python's interpreter lock, the web UI, the API and
  the health check went silent for all of it. The container looked alive and
  answered nothing. The cost grows with the square of the file size, so a larger
  subtitle is not a longer wait but a different order of magnitude.
  Blocks are now found by walking each line's override tags once, which is also
  the correct reading — ASS resets override tags at every event, so a block
  cannot span two of them. The same file is now sanitized in under half a
  second, byte for byte identically.
- **Translated dialogue is no longer eaten between two drawing tags.** The same
  spanning pattern deleted everything between an unclosed `{\p1}` and any later
  `{\p0}`, including the dialogue lines in between, which had nothing to do with
  either. Lines are only ever stripped within their own event now.
- **Duplicate scan works again.** Starting a scan answered `200 scanning` and
  then nothing happened: the worker runs on a background thread, where Flask's
  request context no longer exists, and it died on the first piece of app state
  it touched. Because the endpoint had already answered, the failure showed up
  only if you polled the status endpoint and read `result.error` — from the UI
  the scan simply never finished. SHA-256 deduplication was unreachable through
  the API for the whole 1.14.0 RC cycle. The worker now carries its own
  application context, and a regression test runs it on a real thread, since
  calling it inline lets the test client's context hide the bug.
- **The extractor only extracts the languages your profile keeps.** Every text
  track in a container used to be extracted and the foreign ones trashed
  afterwards — on a Blu-ray remux with 19 subtitle tracks that was thirteen
  full reads of a 7.7 GB file per pass, and because the nightly cleanup
  emptied the trash's evidence, the next day's pass did it all again. One
  production install logged 4 152 extract passes and 3 136 trashed sidecars
  in a single day. In the hours between extract and cleanup the wanted search
  found the Vietnamese sidecar and translated it into German. Tracks outside
  the profile's languages now stay in the container untouched; unclassifiable
  tags (`und`) are still extracted. The container-removal opt-in keeps
  stripping the foreign tracks it always stripped — they are named directly
  now instead of being extracted first.
- **A sidecar is only "already extracted" if its letters agree with its name.**
  Fourteen `.de.srt` files next to Blu-ray remuxes held the container's
  Arabic track (a spring-2026 extractor had written the first foreign track
  under the target-language name), and since the canonical-name change in
  1.14.0 the extractor adopted them as the German output on every pass while
  the real German sat at `.ger.srt`. A sidecar whose script contradicts its
  language tag is now moved to the trash and the track re-extracted (or the
  other name used). Files that cannot be read or hold too little text are
  trusted as before.
- **Sidecar cleanup works under bracketed names.** `[Group] Show` in a
  directory or file name is a character class to `glob`, so the extract-time
  cleanup matched nothing there and every foreign sidecar under such names
  survived every pass (`sidecars_trashed: 0` on all 13 episodes of one
  series, daily). Same fix for the signs purge.
- **A translation source is chosen from the configured candidate languages
  only.** With no English sidecar present the fallback took the
  alphabetically first language on disk — Arabic, then Vietnamese — and 24
  episodes were translated vi → de. Sidecars and container tracks in a
  language outside *Translation → Source languages* are no longer used;
  candidates are tried in the configured order. The setting already
  described itself that way; the code now agrees.
- **Provider downloads and translation output are checked against the
  language's writing system.** OpenSubtitles delivered "German" (score 4)
  that was Traditional Chinese and it went to disk as `.de.srt`; a model that
  echoes its input passes the line-count check one line at a time. A download
  whose script contradicts the claimed language is refused and the search
  moves on; a translation batch that comes back in the wrong script fails
  like any other bad batch and never reaches the translation memory. Known
  scripts: Latin, Cyrillic, Greek, Arabic, Hebrew, Thai, Devanagari; a
  Japanese, Chinese or Korean label is never judged, because those releases
  routinely carry romaji, karaoke and English lines. ASS files are judged on
  their dialogue only, UTF-16 files are decoded first, and English under a
  German name is not flagged — that is a language problem, not a script
  problem.

- **The translator can no longer run away with the wanted search.** Steps 2
  and 4 of the per-item pipeline download a source-language subtitle and then
  push it through the LLM on the search thread. The guard that keeps the
  scheduled search out of Step 5 covered only Step 5, so these two were never
  bounded. Measured on one production install on 2026-09-06: a tick ran
  03:13:51 to 04:04:03 against a 1800s timeout, finished its provider work
  after roughly 90 seconds, and spent the remaining 49 minutes in
  `translator.quality`, `translator.ass_flow` and `translation.llm_base`. An
  LLM translation cannot be interrupted, so the tick could not honour its stop
  request either, and was recorded as `timeout_abandoned`. Where a drain
  worker exists, the search now keeps the download and queues the translation,
  the same handoff the bulk sidecar phase already used. Items keep their route
  to a subtitle; the expensive half just travels by the job that owns it.
  Installs with automation off are unaffected and keep translating inline,
  since nothing would pick a queued row up there.
- **A subtitle-automation tick now stops claiming work before its deadline.**
  The drain checked the abort signal between items but had no clock, so the
  JobSpec timeout was the only bound, and a timeout does not cancel: it stops
  waiting and sets the abort event. Ticks doing exactly the work asked of them
  therefore overran the wait and were booked as failures, with their
  deliberate wind-down logged as an error. Same install, same day: 12 of 70
  ticks in 24 hours, mean 2549s against a 2400s timeout. The new
  `subtitle_automation_budget_s` (default 1800) is checked before the next row
  is claimed, leaving the timeout as headroom for the item already in flight.
  Raising the timeout was tried once before, from 600s to 2400s, and only
  moved the same effect.
- **A source that answers empty can no longer wipe its wanted queue.** Sonarr
  and Radarr answer `200 []` while they are still starting. When Sublarr
  boots in the same second (a power-loss recovery, a stack restart), the
  boot-time full scan saw zero series, and the cleanup that followed removed
  every Sonarr wanted item whose path the scan "had not seen" — 11 862 rows
  on 2026-09-04, 11 308 on 2026-09-01, re-created minutes later as fresh
  rows with no search history, and every queued translation for them dropped
  as an orphan. The 2026-08-30 guard only covered a source that raised.
  Two guards now: a source returning nothing while rows still belong to it
  is treated as unavailable (flagged, nothing pruned, watermark frozen), and
  the cleanup itself refuses to remove more than half the table in one pass.

- **Every HTTP request now leaves a trace.** Sublarr recorded no requests at
  all: `record_http_request` and its metrics existed but nothing called them,
  and gunicorn ran without an access log — so a request answered cleanly with
  a 4xx vanished without a line anywhere, which is exactly how an entire test
  campaign, and by extension any user's report of a bad response, was
  invisible from the inside. The existing recorder is now wired to the request
  cycle (`sublarr_http_requests_total` carries method, route and status;
  `sublarr_http_request_duration_seconds` the latency; the in-progress gauge no
  longer drifts on error paths), and gunicorn writes one access line per
  request into `docker logs`. The metric is labelled by the route template,
  not the concrete path, so a per-id URL does not mint a new time series. The
  access line logs the URL path only, never the query string — the API key may
  travel as `?apikey=`, and the default gunicorn format would have written it
  in clear text to every line and every support bundle.

- **Two hostile paths on the subtitle endpoint answer 4xx instead of 500.**
  The access check itself was never in question — anything outside the media
  library gets 403 — but two inputs reached code that was not expecting them.
  A path carrying an embedded NUL raised out of `os.path.realpath` inside
  `is_safe_path`; the guard now answers False for a path the operating system
  refuses to look at, which fixes every caller rather than one route. And a
  *directory* passed both checks and was handed to ffmpeg, which failed with
  "Is a directory" — it is refused with 400 before the conversion now.
  POSIX-only in effect: Windows' `realpath` does not raise on a NUL, so a
  development box never saw the first one, and every Linux install did.

- **A translation may no longer invent a line break in the other spelling.**
  The guard that removes breaks a source line never had only ever looked at
  ASS's hard break. The models emit the soft one too, it passed unfiltered
  into the translation memory, and every cache hit re-served it. On one
  production install: zero invented hard breaks left, **459 invented soft ones
  out of 254 196 entries** — and still accumulating daily while the release
  candidate ran. Both spellings are now treated as what they are, one break;
  a line whose source carries a break of either kind is left alone, including
  one the model merely re-spelled. `tm3_strip_soft` repairs the entries that
  were already written (see Upgrade notes).

- **`GET /api/v1/wanted?page=0` no longer answers 500.** The offset was
  computed as `(page - 1) * per_page` without clamping and reached Postgres as
  `OFFSET -50`, which it refuses outright; `per_page=0` divided by zero one
  line further down. Both are clamped now, the same way
  `db/repositories/blacklist.py` has clamped since before the bug existed.
  Worth knowing why it survived a green suite: the tests run on SQLite, and
  SQLite accepts a negative OFFSET silently and returns rows. Only a Postgres
  install ever saw it — and every Sublarr install that uses Postgres did.

- **A region subtag can no longer smuggle a same-language request past the
  backstop.** `en-US → en` was let through: the language table maps the
  aliases it knows (`eng`, `pt-br`) and hands anything else back untouched, so
  `en-us` never equalled `en`. The comparison now uses the primary subtag.
  Deliberate consequence: a script conversion such as `zh-Hans → zh-Hant` is
  refused as well, because it is not translation — it is an LLM round-trip on
  one and the same language, which is precisely what this guard exists to
  prevent.

- **Same-language "translation" can no longer happen — anywhere.** On an
  install whose source language is English, a wanted item whose *target* is
  also English could reach the machine-translation fallback: Steps 2/4 of the
  wanted search downloaded an English "source" subtitle and pushed it through
  the LLM as an en→en translation, and the embedded path did the same when a
  stream carried no language tag and the target equalled the assumed source.
  The model, asked to do something senseless, answered with German under an
  `.en` label (two subtitle files corrupted, 1 326 same-language translation
  events, 1 221 poisoned translation-memory rows — the exact defect class
  this release's `tm2_drop_same_lang` migration cleans up after). Three
  layers now prevent it: Steps 2/4 skip outright when the item's target IS
  the source language, `translate_file` never uses an embedded stream in the
  target language as a translation source, and the translation manager
  refuses any same-language request loudly so a future caller bug surfaces
  as an error instead of corrupted output. Found by the rc.3 long-term watch.

- **A wanted scan whose source errored no longer prunes the wanted queue.**
  The scan already refused to prune after a stop request, but a source that
  *failed* — e.g. the boot-time scan racing a Postgres that is not accepting
  connections yet — contributed an empty path set and the cleanup deleted
  that source's entire queue against it (9 369 wanted items dropped to 154
  in one pass, returned 35 hours later as brand-new rows with reset search
  counts, and re-searched an 11k backlog against provider quotas). A failed
  source now skips the prune and freezes the incremental watermark, exactly
  like an aborted scan.

- **Six bugs from a field report, all reproduced before being fixed.**
  Two Subliminal-wrapped providers failed *every* search because the vendored
  cache region was never configured — Sublarr does not run the command-line
  entry point that configures it, so any cached lookup raised. NapiProjekt
  raised on every search too: it is hash-only and Sublarr never computed the
  hash, so an unguarded dictionary access threw hundreds of times a day; the
  hash is computed now, and where it cannot be, the search is skipped rather
  than attempted. OpenSubtitles results arrived through the Subliminal wrapper
  with no score at all, because the result mapper read a release field that
  class does not have. OCR and spell checking shipped as code with their
  Python bindings missing from the image — the Tesseract binary, the hunspell
  dictionaries and the language packs were all present and unreachable. And
  jimaku sent its API key with a `Bearer` prefix the service rejects, so every
  request failed whatever the key, which then looked like an expired
  credential.

- **The translation memory drops entries that were never translations.** The
  per-line quality retry recorded its work under the globally configured source
  language rather than the real one, so a job targeting English was stored as
  `en -> en` whatever the source actually was. None of those rows are harmless:
  on the reference install all 5 302 differ from their source, and they turn out
  to be French source text stored against German output. Each was served
  verbatim on a cache hit, putting German into an English subtitle. A migration
  removes them on upgrade. Nothing is lost that matters — a cache entry is
  regenerated by the next translation, and no subtitle content lives only here.

  The quality retry was not the only writer, which is why the migration alone
  was not enough: on our own production instance it cleaned the table at the
  upgrade, and the wanted-search and embedded-stream paths refilled it with
  1 221 fresh `en -> en` rows within two days. Those paths are closed by the
  same-language fix above, so this migration is now a one-time cleanup rather
  than a recurring one.

- **A misspelled setting is refused instead of silently stored — and six
  settings the UI offers finally work.** `PUT /config` checked its keys against
  `Settings.model_fields`, an attribute the composite `Settings` class does not
  have, so the list of valid keys was empty on every call and the guard read
  `if not valid_keys or …` — which accepts anything. A typo answered `200 saved`
  and wrote a key nothing ever reads, with no way to notice; the same hole let
  the endpoint write keys it has no business writing, `ui_password_hash` among
  them (verified, not assumed). Unknown keys now get a 400 that names the key.

  The credentials that guard Sublarr itself — `ui_password_hash`,
  `ui_session_secret`, `ui_auth_enabled` — are refused by name rather than by
  being absent from the list. They have to be: the valid set includes keys
  already stored, and on any install where a password has been set the hash is
  a stored key, so it would otherwise have become writable through a route that
  never asks for the current password. They keep their own endpoints, which do.

  Turning the check on required fixing what it exposed: six keys the settings
  page writes were never declared as fields — the translation-memory and
  translation-quality pairs, and `base_url`. Because `GET /config` returns the
  declared fields only, the page could not read its own stored values back and
  rendered its fallbacks instead: an install with a quality threshold of 35
  displayed 50. All six are declared now, so they save *and* show correctly.
  `base_url` is declared but still consumed by nothing — running under a path
  prefix is not implemented, and the control has never done anything.

- **Importing a configuration works again.** `POST /config/import` derived its
  list of valid keys from `Settings.model_fields`, but `Settings` is a plain
  composite class and has no such attribute, so the guarded expression fell
  through to an empty set on every call. The endpoint is fail-closed, and an
  empty set reads as "cannot determine valid keys" — it answered 500 to every
  import that has ever been made. Nothing covered the route, which is how a
  fully dead endpoint stayed unnoticed. The key set now comes from the two real
  settings models plus whatever is already stored, so keys that live only in
  the database — the quality thresholds, the usage-stats consent — survive a
  restore instead of being dropped.

- **A translation with an explicit source language keeps it to the end.** The
  first call honoured the language the subtitle is actually in; every step after
  it read the globally configured source instead — the retry after a failed
  validation, the per-line quality retry, and the language written into the
  `.nfo`. Where the configured source is also a target language, that turned a
  German-to-English job's retries into "English to English": German text went to
  the model under the wrong instruction, and the result replaced the line
  whenever it scored higher. On the reference install 13 447 such calls were
  recorded between 16 July and 28 August. Every step now uses the same resolved
  language, and the tests cover the retry path that no test had entered before.
- **An extracted subtitle is filed under the language code the rest of Sublarr
  uses.** Matroska tags tracks `ger`/`eng`; that tag went into the filename
  unchanged, so a `.ger.srt` appeared next to the `.de.srt` already there and
  players offered the same language twice. Worse, the check that skips
  extraction when a sidecar already exists looks at exactly that path, so it
  never saw the file beside it and extracted the track again on every pass. On
  the reference install 2 406 episodes carried German under more than one code,
  1 946 of them with differing content. New extractions are named canonically
  and the skip now works; an unrecognised tag is left alone rather than guessed
  at. A sidecar already on disk under the old raw-tag name still counts as
  extracted, so the rename does not make Sublarr blind to a file it wrote
  itself and put the same track on disk twice. Duplicates already there are not
  touched — they are two different subtitles, and which one to keep is not a
  decision this can make.

- **A database that predates Alembic gets the automation queue back.** Such an
  install has no `alembic_version` table, so it never replays migrations and
  builds its schema with `create_all()` instead — and that adds missing tables
  but never missing columns. The three columns the queue gained in August
  (`task_type`, `source_language`, `video_path`) were never added to the list
  that patches exactly this case, although the code says in so many words that
  they must be. The result was a queue the ORM could not read at all: the drain
  worker died at every boot with `no such column`, and nothing was extracted,
  translated or synced through it. The columns are now patched in on startup,
  and a test enforces the rule that was only written down before.

  One part of those migrations cannot be repaired this way. They also widened
  the queue's unique key from `(wanted_item_id)` to
  `(wanted_item_id, task_type, file_path)`, and SQLite can only do that by
  rebuilding the table. On such an install one item therefore still cannot hold
  two different task types at once — a far narrower limit than the boot crash,
  and it is not new.

### Security
- **socket.io-parser raised to 4.2.7.** The version pulled in by
  `socket.io-client` was affected by GHSA-2m8v-j782-fhvr, in which a packet
  announcing binary attachments but carrying none leaves the parser holding
  the reconstruction buffer indefinitely — repeated, it exhausts memory in the
  browser tab. Sublarr keeps a Socket.IO connection open on every page for
  live progress, so the parser is always in the path. Only the transitive
  dependency moves; `socket.io-client` stays on 4.8.3.

## [1.13.4] - 2026-08-28

### Fixed
- **Auto-sync no longer dies on — or destroys — backups from an earlier
  install.** The sync path copied the subtitle onto its `.bak` with
  `shutil.copy2`, which first overwrites the content and then fails setting
  timestamps when the existing backup belongs to another uid (the container's
  PUID changed over the years). 53 queue items failed that way daily for
  weeks, each attempt corrupting its own undo point before erroring out.
  Sync now honours the single-slot rule every other path already follows —
  an existing backup is the original text and is never overwritten — and a
  missing one is created via an atomic temp-file rename that never touches
  the destination's metadata.
- **Queue rows for deleted episodes stop retrying forever, and finished rows
  are cleaned up.** An extract task whose wanted item had been removed raised
  an error the worker read as retryable, so 25 rows for long-gone episodes
  cycled the backoff ladder daily. A vanished item is now terminal, matching
  the translate task's contract. The queue also gets retention at last: done
  rows go after 7 days, terminally-failed ones after 30 — on one install
  5 429 done rows had accumulated, 3 179 of them for items deleted months ago.
- **A provider whose auto-disable cooldown expired months ago is re-enabled
  again.** Clearing the flag only happened as a side effect of searching, so
  a provider filtered out before that point kept its stale flag forever —
  and the nightly degradation check alerted on it every day (one install:
  disabled April, still "disabled" in August). The check now uses the
  expiry-aware read and thereby heals exactly the rows nothing else touches.
- **A single unusable batch no longer costs the whole episode.** Translation
  stopped at the first batch a model could not deliver, and since those
  failures are deterministic the next run died at the same place: the same
  error texts recur on nine of the last ten days in production, i.e. the same
  files failing nightly. A batch that survives neither the first attempt nor
  the strict retry is now translated in halves instead, down to single lines
  if it must. Only a line that still fails ends the file, and every result is
  screened for chat filler on the way back however small the batch became.
- **A batch that comes back with the right number of lines is now also checked
  against the right sources.** A model can split one subtitle line across two
  output lines and merge two others further down: the total is exactly what was
  asked for, so every count-based guard passes, while the lines in between sit
  against the wrong subtitle events and the dialogue runs out of sync on screen.
  Measured on a real episode, seven of fifteen lines in one batch were displaced
  this way, and because an accepted batch is written to the translation memory
  it would be served again on every later hit. Sublarr now checks that words
  which survive translation intact — names, places, numbers — still appear on
  the line they started on, retries once when they do not, and hands the batch
  back to be translated in halves if the retry drifts as well.

  It is a net, not a guarantee, and the holes were measured rather than
  estimated: across 123 real batches from five episodes it saw 31% of the
  displacements it was shown and missed 69%, because a word can only vouch for
  a line if it happens to sit inside the displaced run. What it catches is the
  damage worth catching — 75% when fourteen lines of a batch are displaced
  against 5% when two are. It never mistook a correct batch for a broken one in
  1728 of them, and never misjudged the displacement it did find.

- **The model is now asked to number its output instead of being forbidden to.**
  Measured over 65 real batches against the production model and host, that
  single change took the batches that die even after the retry from 10 to 1,
  and cut the invented hard breaks from 319 lines to 39 as a side effect. A
  blind third-model judge scored the old and new prompt level, so the
  improvement costs nothing in German. The strict retry no longer contradicts
  the prompt it is retrying by demanding "no numbering".
- **Output that arrives with a stray line break is repaired rather than
  rejected.** Models write a hard break and then a real newline after it, so
  the marker lands alone on a line of its own or splits one translation across
  two — both of which read as "too many lines" to every count check. Over the
  same 65 batches, dropping the marker-only lines repaired three of the five
  over-long batches and altered none of the 57 correct ones.
- **A number that belongs to the subtitle is no longer eaten.** Line numbering
  was stripped with a pattern that removed any leading number, so a line such
  as `13: The Marionette's Banquet` lost its opening. Only the number a line is
  actually expected to carry is removed now, and the shapes the old pattern
  missed (`1)`, ` 1:`, `1 :`) are removed too instead of reaching the subtitle.
  The repair moved to the shared path, so ChatGPT and Claude — which never
  stripped numbering at all — are covered as well.

- **Translations no longer come back with line breaks the original never
  had, and the ones already stored are repaired.** Local models append a
  literal `\N` — an ASS hard line break — to lines that had none, and because
  the line *count* is still correct nothing in the pipeline could see it. On
  one measured file the model invented a break on 15 of 45 lines, and the
  German subtitle that shipped carried 160 breaks where its English source had
  28, so it wrapped differently from the original throughout. Where the source
  line has no hard break the translation no longer keeps one either; a break
  the subtitle genuinely asked for is untouched.

  Every accepted batch was also written to the translation memory, so the
  damage outlived the file that caused it: on one install 58 012 of 160 932
  stored entries (36%) carried a break their source line does not have, and
  each was re-served on every cache hit. A migration strips those in place on
  upgrade, using the same rule as the live path.

- **Opening and ending songs are no longer machine-translated.** Sublarr
  recognised a song style only when it was named exactly `OP` or `ED`, which
  misses the naming almost every release group uses — `OP Romaji`,
  `ED English`. Those styles were then treated as dialogue, so the romaji
  (transliterated Japanese, not a language anything can translate) went to the
  translation backend and came back as invented German. On one episode that
  was 92 of 403 lines. Such styles now join the signs and songs that are kept
  as-is. The match is deliberately narrow — a style named after a character,
  `Ed` or `Ed Smith`, stays dialogue.

## [1.13.3] - 2026-08-24

### Fixed
- **A handful of stubborn subtitle files no longer stops every other
  translation.** When a local LLM answers with the wrong number of lines for a
  batch, that batch cannot be used — but the backend itself is plainly
  healthy: it was reachable and answered twice, once normally and once on the
  strict retry. Sublarr was nonetheless counting each of those as a backend
  failure, and the circuit breaker opens after five consecutive ones. On one
  library exactly five wanted items reproduced a line-count mismatch every
  single day, which was enough to trip the breaker; with a fallback chain
  holding a single backend, every unrelated translation queued behind it then
  failed outright with "No usable translation backend". Translation on that
  install had been stalled for three days for that reason alone.

  A wrong-shaped answer, and likewise a refusal by a content filter, is now
  treated as a property of the batch rather than of the backend. Such failures
  are still recorded in the backend statistics so they remain visible, but they
  no longer count towards the breaker. A backend that genuinely cannot be
  reached still trips it exactly as before.

## [1.13.2] - 2026-08-23

### Fixed
- **AnimeTosho stopped throwing away half its own results.** The search
  timeout each provider gets is derived from its average response time, and
  AnimeTosho's average was being computed over a population that was two
  thirds not-searches: when a wanted item reached it with no series title and
  no title, it returned an empty result in zero milliseconds, and that counted
  as a search. On one library, 3593 of 4998 recorded searches were these
  no-ops. They pulled the average from 15.6 seconds down to 4.2, which set the
  provider's ceiling to 14 seconds — below the 16.5-second median of a search
  that actually happens. Nearly half of its genuine results were being
  discarded as "too slow" because most of its "searches" never happened.

  A provider that cannot answer a query now says so instead of returning an
  empty result, and that answer is recorded as a skip rather than a search.
  The Providers page also stops counting those as failed searches, so the
  success rate shown there reflects real attempts.
- **A provider is no longer asked for a language it does not serve.** Every
  language-specific source already refused those queries — but only after
  being started and timed, so each refusal was recorded as an instant search.
  On one library that produced 29 345 "searches" for the Polish-only provider
  averaging zero milliseconds, and similar figures for the Romanian and
  Japanese ones. Those providers are now skipped before the request, with the
  reason shown in the search decision log, and their statistics describe real
  attempts. A provider that declares no language set is never skipped this
  way, since it may serve anything.
- **A query with no title is no longer sent to AnimeTosho as a bare episode
  number.** The title was checked only after the episode number had been
  appended, so an item with no series name searched for " 03" and matched
  loosely against the whole index.

## [1.13.1] - 2026-08-22

### Fixed
- **A translation can now be interrupted, and the scheduler history says so
  honestly.** Two separate faults produced the same misleading entry. The drain
  worker could only stop between queue items, but one item is a whole
  translation — measured at up to 16 minutes against a 15-minute allowance — so
  a stop request landing early in one could never be honoured in time, and the
  run was filed as "asked to stop and still running". It now stops at the next
  batch boundary, keeps every batch it already finished, and resumes from there
  on the next pass. The episode goes back in the queue instead of counting a
  failed attempt: the scheduler running out of time is not the episode's fault,
  and spending one of its attempts is how episodes end up buried.
- **A scheduled job that never ran is no longer reported as one that refused to
  stop.** When every scheduler worker was busy for a job's whole allowance, the
  firing waited in the queue without executing a line — and was then recorded as
  if it had ignored a stop request, sending you looking for runaway work that
  did not exist. It is now named for what it is and points at the real cause,
  which is a saturated worker pool.
- **The provider test button now asks what the real search asks.** It built its
  own simplified query, which providers that match through AniDB — AnimeTosho in
  particular — could never answer, so a "no results" from the button told you
  nothing about them. It now builds the query with the same code the scheduled
  search uses, metadata enrichment and AniDB resolution included.

## [1.13.0] - 2026-08-22

### Added
- **Languages can be excluded per provider.** When one provider does a
  language well and another serves it in poor quality, the weaker source
  can now be shut off for exactly that language: each provider's settings
  page has an "Excluded languages" selector, and an excluded language is
  neither searched nor accepted from that provider (#192). A provider
  whose requested languages are all excluded is skipped and says so in
  the search decision log.

### Security
- **A config import or backup restore can no longer plant provider
  credentials.** Both paths carried their own hand-written list of keys a
  payload may not set, and neither had been extended when Addic7ed,
  Turkcealtyazi and Titlovi added credentials of their own — so an import
  could set them. Both now derive the list from the same classifier that
  decides what gets encrypted at rest, which also covers whatever provider
  is added next.

### Fixed
- **A throttled Shoko server is no longer reported as a rejected API key.**
  A 429 from Shoko was folded into the generic failure branch, so being rate
  limited looked like a credential problem. It is named for what it is now.
- **Turning on a language exclusion takes effect immediately.** Results
  cached from before the change kept being served for the lifetime of the
  cache entry, and a provider that answered with an unexpectedly capitalised
  language code slipped past the filter entirely.
- **Titlovi actually works now — it authenticates.** The provider queried
  the Titlovi API anonymously with English language names, but the API
  requires a titlovi.com account (username/password, exchanged for a
  token) and speaks native language names — every search came back empty
  (#191). The provider now logs in, renews its token when it expires,
  sends the request format the API expects, and picks the right episode
  out of season-pack archives. Credentials are configured under
  Settings → Providers; without them the provider disables itself with a
  clear message instead of failing silently.
- **The Titlovi password no longer reaches the log.** The provider sends
  its credentials as query parameters, and a failed request quoted the
  whole URL back in its error message — so any DNS hiccup or timeout wrote
  the password in plaintext to the log file, the log viewer and the support
  bundle, where the anonymizer's length threshold let short passwords
  through. Credential-bearing parameters are now masked before anything is
  logged. Anyone who configured Titlovi on an unreleased build should
  rotate that password and clear old logs.
- **Shoko connection test no longer rejects a valid API key.** The test
  probed an endpoint that does not exist on current Shoko servers, so
  every connection attempt reported "apikey rejected" even when the key
  was valid (#193). The probe now uses a real endpoint, and only an
  actual 401/403 is reported as a rejected key. Username/password login
  also uses the current Shoko sign-in endpoint, falling back to the
  legacy one for older servers.

## [1.12.2] - 2026-08-21

### Fixed
- **A failed translation no longer buries the episode forever.** When the
  translation backend was unreachable (local LLM down, quota exhausted) or
  the translate step crashed, the episode was marked failed — a state the
  search scheduler never looks at again, so it stayed without a subtitle
  even after the backend recovered. One production outage buried 21
  episodes this way. Such episodes now return to the wanted pool with an
  escalating retry backoff (6 hours up to 30 days) and heal themselves
  once translation works again. The same applies to forced-subtitle
  episodes, which used to be failed permanently after a single empty
  search — a miss now counts as a regular miss with the usual retry and
  slow-mode escalation. Episodes already buried by earlier versions are
  returned to the wanted pool automatically on upgrade, and the Health
  page now labels these states ("File missing", "Translation error") and
  keeps the error message visible.
- **A vanished media file pauses the episode instead of failing it.** A
  missing file is usually a mount or permission fault, not a property of
  the episode. Instead of being marked failed permanently, the episode now
  retries on the same escalating backoff and heals itself when the mount
  returns.
- **The OpenSubtitles connection test no longer reports a false error for
  API-key-only setups.** The health check probed an endpoint that requires
  a user login, which an API-key-only configuration never has — searches
  and downloads worked while the provider showed red. The check now probes
  what the configured auth mode can actually answer.

## [1.12.1] - 2026-08-20

### Fixed
- **A fruitless search no longer makes the episode invisible to every later
  search.** With the automation queue enabled, an episode whose provider
  search came up empty was marked as being searched and then simply left
  that way — never returned to the wanted pool, never given a retry, and
  never handed to the queue either. Every four-hour search run stranded
  every unsuccessful item this way (one production library accumulated
  7,878 of them in a day), silently draining the backlog until nothing
  searchable remained. An empty search now counts as a regular miss again —
  the episode returns to the pool with the usual retry backoff — and a
  safety net guarantees that no exit from a search, including cancellations
  and crashes, can leave an episode stuck in the searching state. Episodes
  already stranded by an affected version are returned to the wanted pool
  automatically the next time Sublarr starts, keeping whatever retry backoff
  they had earned.
- **The model's chat replies can no longer end up inside a subtitle file.**
  Asked to translate a single line, the model would occasionally answer
  conversationally — "Okay, please provide the English subtitle lines you
  want me to translate" — and that reply was stored as the translation. The
  existing line-count safeguard cannot catch this case, because a chat reply
  is exactly one line. Worse, the reply also entered the translation memory,
  from where it replayed into every later file whose English line matched:
  on one production library, 1124 such lines had accumulated and episodes
  finished weeks later still carried them. Every translated batch is now
  screened for assistant-speak before it may reach the file or the memory;
  a batch that fails the screen fails the translation, which is then retried
  as usual. Single-batch files also gained the line-count check that larger
  files already had. Existing poisoned memory entries have to be cleaned up
  once by hand.
- **An interrupted remux no longer leaves gigabytes behind in the library.**
  A remux writes its output beside the episode rather than in a temporary
  directory, and removes that work file if the remux fails. A process that is
  killed outright — a container restart partway through, an out-of-memory kill
  — never gets that far, so the half-finished file simply stayed there, at
  full size, and nothing ever collected it. One library had accumulated
  thirteen of them totalling 23 GB, the largest over 6 GB each. Work files are
  now named so they are hidden from the library and recognisable as Sublarr's
  own, and each remux clears any that an earlier run abandoned in the same
  folder. Only files carrying that name and older than six hours are eligible,
  so a remux running at the same time is never disturbed. Leftovers from before
  this release are not covered by the automatic clean-up and can be removed by
  hand — they match `tmp*.mkv` next to the episode.
- **A remuxed episode no longer becomes unplayable in the media server.**
  Stripping a subtitle track writes the new file to a temporary one and swaps
  it into place. That temporary file is always created readable by its owner
  only — a detail of how temporary files work, independent of any configured
  permissions — and the swap carried those permissions onto the episode.
  Sublarr and the media server usually run as different users, so the server
  lost the right to open the file: playback failed with "Permission denied"
  while the library entry still looked perfectly healthy, with artwork,
  subtitles and metadata all in place. Nothing in the logs pointed at Sublarr,
  because from its side the remux had succeeded. The episode now keeps the
  permissions it had before the remux. Files already affected keep their
  permissions and need to be corrected once by hand; subtitle sidecars were
  never affected.
- **An interrupted translation no longer starts from scratch.** Translated
  lines were written to the translation memory only once the whole file was
  finished, so a translation that stopped partway — a batch the model
  answered badly, a restart, a timeout — kept nothing at all. A failure on the
  last batch of a long episode discarded every batch before it; failures as
  deep as batch 150 were observed. Each batch is now stored the moment its
  result is verified, so a second attempt pays only for what is left. Nothing
  is written twice and no extra work is done — only the timing of the write
  changed.
- **A failed translation is no longer recorded as finished.** When the
  subtitle-automation queue translated a file and the translation failed, the
  queue marked the item done anyway. Nothing retried it and nothing showed it
  had failed — the episode simply stayed without its subtitle while the queue
  reported success. Measured on a production library, two thirds of the items
  the queue reported as finished in one 50-minute window had produced no
  subtitle at all. Failures now return to the retry schedule with the
  translator's own error attached. Expect the queue to report more failures
  than before: it is now reporting them.
- **Automatic timing correction no longer holds up the scheduled search.**
  Correcting one subtitle's timing is allowed to take ten minutes, and it
  cannot be interrupted once it has started. It ran in the middle of the
  search, so a search asked to stop had to sit and wait for it — three
  scheduled searches in a row were recorded as overdue for this reason alone,
  even though every other part of them stopped promptly. The correction now
  goes on the subtitle-automation queue and happens just after the search
  instead of inside it. Nothing is lost and nothing is skipped: the subtitle
  is on disk either way, and the correction follows within the next couple of
  minutes. It also no longer depends on whether subtitle automation is
  switched on — it follows its own setting, as it always appeared to, and
  queued corrections are dropped rather than left waiting if you switch it
  off. Corrections go ahead of queued translations, since a correction is
  worth little long after its download and takes a fraction of the time. A
  timing shift so large it is rejected as implausible is recorded once
  instead of being retried on a schedule; a correction that found no
  ffsubsync installed keeps trying, so installing it later still rescues
  everything queued in the meantime.
- **Log lines from a scheduled run now say which run they came from.** Every
  line produced outside a web request looked identical, whether it came from
  the scheduled search, from a Sonarr notification arriving at the same
  moment, or from the queue worker. When a search overran its budget there was
  no way to tell which of the three was still working — the evidence needed to
  diagnose it and the noise obscuring it were indistinguishable. Lines
  belonging to a scheduled run now carry that run's name and id, and two runs
  of the same job are told apart. Everything else is unchanged.
- **The support report counts errors correctly again**, and structured JSON
  logs carry a correlation id. The report groups the last day's errors by
  message; the newly added run id sat inside the part it read as the message,
  so each run's errors were counted separately instead of together — exactly
  the errors worth counting. Separately, JSON log output only ever carried an
  id for web requests, so scheduled and queued work reached a log collector
  with nothing to correlate on. Both now read the same id the plain-text log
  shows.
- **The scheduled search no longer translates at all.** The previous release
  stopped it from doing so in bulk, but not for single items: when no provider
  had a subtitle for a title, the search pulled the track out of the file and
  translated it on the spot, in the middle of the run. That extraction alone is
  allowed five minutes, while a run gets sixty seconds to wind down — so a run
  asked to stop kept waiting for the item it had started and was recorded as
  overdue. This work now belongs to the subtitle-automation queue. Installs with
  automation switched off keep translating during the search, since nothing else
  would pick the work up. Manual searches and the API are unchanged.
- **Sonarr and Radarr no longer report a failed notification for every
  download.** They send two notifications per import: one for each imported
  file, and a second summarising the whole operation. Only the first carries a
  file path, and Sublarr answered the second with an error — so every single
  import left a stack trace in Sonarr's log, for something that was working
  correctly. The summary is now acknowledged and skipped, as the
  movie-file-deleted event already was, and recorded quietly since the files it
  lists have already been handled one by one. A notification Sublarr does not
  recognise is still reported, and now names what it contained, so a genuine
  problem no longer has to compete with a permanent stream of harmless ones.
- **Cancelling a search now actually stops it.** Asking a running search to
  stop reached the loop that hands out work, but not the work itself: the
  stop signal did not cross into the threads doing the searching, so every
  check inside them read "carry on". Automatic subtitle timing correction,
  which never asked in the first place, kept starting fresh runs — each up to
  two minutes long, four of them measured in the seven minutes after a stop
  was requested. A cancelled search therefore had no predictable end at all;
  it lasted as long as the downloads still in progress felt like being
  corrected. The signal now reaches the workers, and timing correction is
  skipped once a stop has been asked for. Already-downloaded subtitles are
  untouched — only the optional correction waits for the next run.
- **The scheduler stops calling an orderly stop an abandonment.** A job that
  overran its limit was asked to stop and given 60 seconds to leave. That is
  less time than one item of work takes to finish: the search waits for the
  files already in flight, and re-syncing a single subtitle to its video alone
  takes up to a minute. Measured on a real library, both jobs stopped
  cooperatively after one to five minutes — and every one of them was logged
  as having ignored the request. Since that entry is meant to warn about a run
  that is genuinely still going, it had stopped meaning anything. Jobs now
  declare how long their wind-down actually takes, measured against a real
  library, and the allowance fits one whole unit of their work — which is the
  granularity at which a job can stop at all. Every other job keeps the
  previous behaviour unchanged. This does not make a job stop sooner, it makes
  the history tell the truth about it.
- **A restart no longer loses a queued item.** If subtitle automation had taken
  on an item and the service restarted meanwhile, the item stayed marked as in
  progress — for a worker that no longer existed. There was no way out of that
  state: no retry, no error, and not even a fresh search brought it back; the
  item simply fell out of the queue. Such items are now released at startup and
  the next pass picks them up again.

## [1.12.0] - 2026-08-14

### Fixed
- **Translating a subtitle no longer blocks every later search.** When an item
  already had a subtitle on disk in another language, the scheduled search
  translated it there and then — minutes of work per item, while holding the
  lock that keeps two searches apart. A run that picked up a hundred such items
  held that lock for about a day, and no provider was contacted in the
  meantime. The search now hands this work to the subtitle-automation queue,
  which already runs extractions with retry, backoff and cancellation, and
  finishes in seconds instead. Installs with subtitle automation switched off
  keep translating during the search, but for a bounded stretch per run rather
  than until the work is done.
- **The search that runs at startup can be stopped like any other.** It was
  started outside the scheduler, so alone among the searches it had neither a
  timeout nor a way to be cancelled — the one entry point where a long run
  could not be ended. It now goes through the scheduler like the scheduled
  ones.
- **The subtitle-automation job stops reporting a failure for every long run.**
  Its timeout was shorter than a single item of its own work, so runs doing
  exactly what they were asked to do were recorded as timeouts and the history
  could not distinguish a stuck job from a busy one. The new limit applies as
  soon as you update; nothing needs to be reset by hand.

### Added
- **Usage statistics report which providers were chosen and which deliver.**
  The existing field could not tell a deliberate selection from a default
  install, because an empty allow-list means "all of them" — so nearly every
  provider looked equally popular. The public chart now also shows whether an
  operator curated a list at all, and which providers actually produced a
  subtitle in the last 30 days. Names only, no counts.

## [1.11.2] - 2026-08-13

### Fixed
- **Scheduled searches could stop for good after one long run.** A search tick
  that found a large number of items with a translatable subtitle already on
  disk took all of them at once and translated them one by one — thousands of
  items, minutes each. Nothing bounded that phase, and it never looked at the
  stop signal, so the scheduler's timeout could not end it: on one library it
  ran for 21 hours. While it ran it held the lock that keeps two searches
  apart, so every following scheduled search was skipped and no provider was
  contacted at all. Both phases stop when asked now, and the local-translation
  phase takes a bounded batch per run.
- **A job that overran its timeout is recorded again.** `timeout_abandoned` is
  17 characters and the column held 16, so on PostgreSQL every attempt to
  record one was rejected and the row silently dropped — the one outcome an
  operator most needs to see was the one that could never be written. SQLite
  does not enforce the length, so this only ever surfaced on PostgreSQL
  installs.
- **Logs survive an update.** The default log path was relative and resolved
  inside the container, so the file was discarded on every recreate — the Logs
  page and the support export read a log that had just reset. The image now
  writes to `/config` alongside the database. Installs that set the path
  themselves are unaffected.
- **The scheduler page says when a job runs next.** It dropped the sign of the
  time difference before choosing its wording, so every future run was
  announced in the past tense: a job due in two minutes read "2 h ago". Read
  literally, the page claimed nothing was scheduled and everything overdue.

## [1.11.1] - 2026-08-12

### Fixed
- **The provider test button on the Providers page works again.** Making the
  download test opt-in per call changed how the test is invoked, and the
  overview page was left calling it the old way. It sent no provider name at
  all, so the test reported "failed" for every provider regardless of its
  actual health. The Providers page in Settings was unaffected.

## [1.11.0] - 2026-08-09

### Added
- **Providers now report which gate is keeping them out of searches.** The
  Providers page raised nothing for a provider held back by the request budget
  or the credential pool: it answered, its breaker was closed, and it took part
  in nothing. Those gates lived entirely inside the search loop. A provider in
  that state now warns, naming the gate and the fix where one exists.
- **Search and download times are recorded separately.** Both used to stamp the
  same field, which made "searches fine, downloads dead" impossible to see —
  the shape of a three-day provider outage reported from the field.
- **The provider test can fetch a real subtitle.** A search-only test passes
  while the download path is dead, because the two use different credentials.
  It is a separate button: a download spends one unit of the daily allowance.
- **A bulk "reset search attempts" action on the Wanted page.** Items that
  exhaust their attempts wait 30 days, which is right while the subtitle is
  what is missing and wrong once the install was. Parked items now also show
  how long they are held, so the idle part of a queue is visible at a glance.
- **Optional alerting when a provider degrades quietly** — auto-disabled, or
  still searching while nothing downloads. Off by default, at most one alert
  per provider per condition per day.
- **The foreign-tracks sweep now runs in batches and can resume.** A pass over a
  large library ran as one piece and started from the beginning after a restart.
  The sweep now keeps its progress in its own table, works in batches, and picks
  up exactly where it stopped — keyed to a hash of the resolved configuration, so
  a changed setting cannot silently continue a run made under the old one. File
  enumeration streams instead of loading everything into memory and prunes
  excluded folders while walking rather than afterwards. A dedicated scheduler job
  is registered. The feature ships **disabled**.
- **Log files now say where they came from.** A line naming the version,
  platform, whether it runs in a container, the database backend, the deployment
  mode and the rotation window is written when the app starts and again on every
  rotation — so a rotated file explains itself too, and an instance that upgrades
  with an existing log file is identifiable from the next line onwards.
  Establishing which machine an attached log came from previously took hours of
  guesswork.
- **The request id now appears in the ordinary text log.** Only the error line
  carried it before, which made everything a request did *before* failing
  impossible to find.
- **The foreign-tracks sweep is ready for large first runs.** The cleanup rule
  that strips embedded foreign-language subtitle tracks from existing files
  gained three controls for sweeping a big backlog safely: it can be scoped to
  specific subfolders (and exclude download staging or disc-rip masters), it
  stops itself before free disk space drops below a configurable floor, and an
  opt-in verify-then-release mode re-checks every rewritten file — video stream
  present, no foreign tracks left — before releasing that file's safety backup,
  so the sweep no longer needs to hold a backup of every touched file at once.

### Changed
- **`GET /api/v1/logs/download` now returns the anonymised support bundle**
  instead of the raw log file. The raw log exposes host paths, IP addresses and
  the hostname that the export redacts, and it arrives without the context a
  diagnosis needs — version, platform, deployment mode, top errors. Pass `?raw=1`
  for the previous, unredacted file. Scripted callers of this endpoint need that
  parameter; the response changes from text to a ZIP.
- **An unconfigured provider is no longer a warning.** Sublarr ships around 29
  providers and a typical install configures a handful; every other one logged at
  WARNING that it had no credentials, roughly a dozen benign lines on every
  startup. In one real user log 91% of all WARNING lines were this single class,
  which is what made scanning a submitted log for warnings pointless. The lines
  remain, one level down.

### Fixed
- **English hearing-impaired subtitles are no longer mistaken for Hindi.** The
  cleanup rule read `Show.en.hi.srt` as language `hi`, so a library keeping only
  English had every `.en.hi` sidecar on its delete list — 621 files on one
  reported install. This was a data-loss path.
- **OpenSubtitles downloads recover on their own.** The download token expires
  after 24 hours while search keeps working on the API key alone, so downloads
  failed indefinitely until the container was restarted. A refused download now
  re-authenticates once and retries.
- **Providers that need no account take part in searches again.** Every
  credential-free provider was skipped whenever the request budget was on,
  which is the default; one install measured a search going from 2
  participating providers to 23.
- **A job that overruns its time limit is asked to stop, and no longer claims
  to have ended.** The scheduler cannot end a running thread, so a job past its
  ceiling kept working while its run was recorded as finished — one sweep read
  a library for sixteen hours after that, and pausing it did not help. Long
  jobs now stop at their next safe point, and a run that did not stop is
  reported as still running.
- **The cleanup statistics page returns data again** instead of failing on
  every call on the default database.
- **The webhook warning fires once per path per start** rather than on every
  event. Sonarr and Radarr cannot sign their webhooks, so this was hundreds of
  identical lines about something the operator cannot change.
- **Published images no longer carry the maintainer's development logs.** The
  default log path is relative, so an install that did not override it appended
  its own lines to a file that already contained a foreign machine's — and a
  support bundle would have carried them.
- **The log rotation setting now actually takes effect.** Log file size and
  backup count could be saved, the UI displayed them, and the API answered
  "changes take effect on next application restart" — but nothing ever read them
  and the handler was pinned to 5 MB × 3. With debug logging enabled that window
  reached only about twenty minutes back, so a user asked to reproduce a problem
  and send the log had often already lost the incident by the time they fetched
  it. Raising the window was the one lever that did nothing.
- **The support bundle contains every rotated log file again.** It read a fixed
  depth of three files, which stopped matching once rotation became configurable,
  so an uploaded bundle silently omitted log history that existed on disk.
- **Long scheduler runs are no longer killed mid-flight.** The Gunicorn worker
  timeout sat below the runtime of the longest job.
- **Local LLM translation of single lines works again.** When a batch held
  exactly one subtitle line, the prompt sent to Ollama dropped the whole
  prompt template and asked, verbatim, `Translate to German: <line>` — with no
  rule about the answer's shape, and with the target language hardcoded
  regardless of what the language profile asked for. General-purpose models
  answered that with an essay ("There are a few ways to translate this ..."),
  which the line-count check rejects, so every such job failed. Measured
  against the models in use, the old prompt got 0 of 10 single lines through
  on `gemma3:12b`; the new one, which keeps the template and names the
  expected line count, gets 10 of 10 — and 10 of 10 on the fine-tuned model
  the single-line path was built for, which the old prompt also did not
  improve on. Batches now name their line count too, which measurably helped
  the fine-tune.
- **The retry after a line-count mismatch actually retries differently.** The
  hardened "return exactly N lines" instruction was only ever put in the
  system message, which the Ollama generate API discards — so the retry
  re-sent a byte-identical prompt and failed the same way. It now travels in
  the message the model actually reads, ahead of the subtitle text rather than
  after it, because a trailing instruction gets echoed back as an extra output
  line.
- **Glossary terms that don't occur in the lines are no longer sent.** They
  cannot change the translation, and they actively damaged it: with a single
  non-matching entry, `gemma3:12b` returned the glossary line itself
  ("Onii-sama → Bruder") instead of a translation in 8 of 16 runs over short
  subtitle lines. That answer is one line, so it passed the line-count check
  and was written straight into the subtitle file.
- **The upgrade scan works again.** Triggering it — manually or on its
  schedule — crashed immediately with a `TypeError` because the scan (and the
  provider re-ranking engine) still used the pre-migration database handle as
  a context manager. Nobody noticed while the scan was off by default; the
  first real run hit it instantly. Both paths now use the session the way the
  rest of the codebase does, and regression tests run them against the real
  session so mocks can't hide this class of bug again.
- **Translating into English works again.** DeepL now rejects the plain `EN`
  target code and demands a regional variant, so every translation into English
  failed, the provider's circuit breaker latched open, and the whole load fell
  through to the slower fallback backend. English targets are sent as `EN-US`,
  while source codes and glossary lookups keep the plain form those two APIs
  require.
- **Providers with a one-per-second limit are usable again.** The safety margin
  was applied to the declared rate limit by rounding down, which turned a limit
  of one request per second into zero — seven providers (among them addic7ed,
  gestdown and tvsubtitles) were then skipped on every search with a confusing
  "0/0" message, and the backlog stalled with no usable diagnostic. A margin can
  now throttle a limit but never erase it.
- **Remux safety backups survive their retention window.** A backup inherited
  the modification date of the file it copied, so remuxing a title that had sat
  in the library for months produced a rollback copy that counted as months old
  the moment it was written — the nightly sweep deleted some of them within
  hours. Backups now expire by their own age.

### Security
- **Pinned a patched WebSocket library.** The real-time connection pulled in a
  transitive dependency version affected by a memory-exhaustion advisory. It is
  now pinned to a fixed release on the production path only, leaving the
  development toolchain untouched.

## [1.10.1] - 2026-08-01

### Fixed
- **Scheduled searches kept their rhythm across restarts.** A job configured to
  search every 4 hours was re-anchored to boot time on every container start, so
  on a day with several restarts the real gaps stretched to 6.5 and 7.7 hours.
  Startup now leaves an already-correct schedule alone; only an actual interval
  change reschedules the job.
- **The cleanup job stopped reporting false timeouts.** Its one-hour ceiling sat
  below what a large library legitimately needs, so long-but-healthy runs were
  logged as failures even though the work completed. The limit now reflects the
  measured runtime.
- **Failed media probes say what went wrong.** Probe errors were reported with an
  empty reason because the underlying ffprobe call suppressed its own diagnostics.
  The cause — a missing file, an unreadable container — now appears in the log.

## [1.10.0] - 2026-08-01

### Added
- **Waveform editor — speech detection, diagnostics and safe repairs.** The
  editor gained a full timing-review toolkit: an opt-in VAD lane showing where
  speech actually is (backed by a new `/audio/speech` endpoint), snapping of
  cue boundaries to those speech edges, CPS reading-speed diagnostics in the
  active-cue bar and cue list, a file-level issue summary chip, jump navigation
  to scene cuts (`C` / `Shift+C`), keyframes and timing defects, loop-audition
  of the selected cue with pre-/post-roll, and a one-click "fix safe defects"
  action with preview and atomic undo.
- **Custom regex scoring rules.** Define your own scoring adjustments with a
  regex and a signed weight — e.g. reward a favourite fansub group or push
  down a release tag you dislike. Patterns are validated on save (must
  compile, max 500 characters) and applied in the penalty-rule pipeline.
- **Global release-group tier ranking.** Rank release groups into tiers once
  and have every search prefer them, instead of maintaining per-series
  preferences.
- **Per-series subtitle format requirement.** A series can require ASS only,
  so styled anime subtitles are never silently replaced by an SRT.
- **Wanted list export.** Download the current wanted list as CSV or JSON.
- **Wanted dry-run preview.** Preview what the automation pipeline *would*
  pick for a batch of wanted items — the full pipeline runs, but nothing is
  written to disk or the database.
- **History rollback and reason column.** Undo a download from History and see
  at a glance why each item was picked.
- **Library health dashboard.** A System Health panel wired to
  `/health/detailed`, plus a sync success-rate statistic and a dedicated
  Providers overview page.
- **Advisory AI subtitle-quality badge.** An experimental, off-by-default
  quality verdict for downloaded subtitles.
- **Editor safety.** Hand-edited subtitles are marked and never auto-replaced
  by the automation, and unsaved edits survive a crash via draft recovery.
- **Hardlink-aware remux.** Container rewrites preserve hardlinks, container
  removal is opt-in, and old backups can be cleaned up manually with a dry-run
  preview.
- **Unified subtitle flag badges and sync status** in list views, plus a
  copy-file-path action on episodes and the movie detail page.
- **Consolidated first-run onboarding** with a library-type step.
- **Custom HTTP/JSON provider (`customapi`).** Connect private subtitle
  servers or adapt any REST API without writing a plugin: a small documented
  search/download contract (see `docs/CUSTOM_PROVIDER_API.md`), configurable
  auth header, response field mapping (dot-notation), extra query params, and
  multiple independent instances via `customapi_instances_json` — each with
  its own stats, health state, and circuit breaker. Pure configuration, no
  third-party code execution.
- **Provider profiles.** A language profile can now carry its own provider
  selection: items assigned to the profile only query the selected providers
  (e.g. Jimaku/AnimeTosho/Kitsunekko for anime, OpenSubtitles/Addic7ed for
  films), while an empty selection keeps today's behaviour of using all
  globally enabled providers. Configured per profile under Settings →
  Subtitles → Languages.
- **Per-profile scoring presets.** A profile can pin one of the bundled
  scoring presets (Anime / Movies / TV) instead of the global weights, so an
  anime profile scores with a stronger ASS/release-group preference while a
  film profile keeps the movie weights — no more global either/or. The
  interactive search shows scores computed with the item's profile preset,
  and preset weights now survive the penalty-rule pipeline (previously a
  preset's `format_bonus` was silently replaced by the rule's weight).
- **Decision log — "Why was this subtitle chosen?"** Every wanted-item search
  now records its full selection pipeline: which providers were searched (hit
  counts, latency, skip reasons like circuit breaker / rate limit / budget),
  how many candidates each filter stage rejected and why (language, format,
  score threshold, blacklist, profile rules, release-group blocks), download
  attempts, the upgrade decision, and the final pick with its score breakdown.
  The log is stored with the download (History → new "why?" action opens a
  modal with a compact view plus an expert mode showing per-candidate
  rejections and provider timings) and, when nothing was found, on the wanted
  item ("Why was nothing found?" action). New API endpoints
  `GET /api/v1/history/<id>/decision` and `GET /api/v1/wanted/<id>/decision`
  serve the payload — handy for sharing in support threads instead of log
  files. Recording can be turned off with the `decision_log_enabled` setting
  (on by default).

### Fixed
- **Login looped back to the login page.** The API-key gate enforced
  `X-Api-Key` unconditionally, although the documented contract is "a valid UI
  session *or* an API key". A freshly logged-in browser holds a session cookie
  but no key yet, so every request 401'd and the frontend bounced back to
  `/login` in an endless loop — with the dashboard flashing briefly first. An
  authenticated session (and a trusted reverse-proxy SSO request) now satisfies
  the gate, in all three places that enforced it: the global request hook, the
  `require_api_key` decorator (video streaming, profile overrides, sync) and
  the Socket.IO handshake — the last of which had been dropping the WebSocket
  silently, degrading log streaming and live updates with no visible error. The
  401 interceptor additionally drops a stale key before redirecting and no
  longer redirects when already on `/login`, so a single background 401 can
  never re-enter the loop.
- **Quality trends returned a server error on PostgreSQL.**
  `/api/v1/tools/quality-trends` failed on every PostgreSQL install, in two
  different ways depending on how old the database was: installs created from
  the current models store `checked_at` as a timestamp and choked on
  `substr(<timestamp>)`, while older installs store it as text and choked on
  comparing that text against a datetime cutoff. Both the day bucket and the
  cutoff now work on a text cast, which is valid for either column type.
  SQLite accepted both forms, which is why the test suite never caught it.
- **Plugin marketplace errored when the registry was unreachable.** The update
  check returned a server error whenever the community registry was offline,
  while the plugin list degraded gracefully for the identical failure. Both
  now degrade.
- **Library health page failed on long-lived installs.** `/api/v1/health/library`
  returned a server error wherever the `circuit_breaker_states` table was
  missing — which is every install whose schema drifted from its recorded
  migration revision. The table is now created on startup if absent, and the
  health overview degrades to "no breaker state known" instead of failing when
  it cannot be read.
- **System health no longer reports "degraded" for an unused Ollama.**
  `ollama_url` defaults to localhost, so any install translating via DeepL,
  ChatGPT or Claude — or not translating at all — permanently had an
  unreachable Ollama, which pinned `/api/v1/health/detailed` at 503 and
  produced a console error on every page load. Ollama now only counts against
  overall health when it is the configured translation backend or its
  fallback; it is still reported truthfully, with a new `in_use` flag.
- **Untranslated text on the Format & Naming and Scoring settings pages.**
  Both pages read the `settings` translation namespace while their strings
  lived in `common`, and no namespace fallback is configured, so i18next
  printed raw keys like `settings.subtitles.scanFilters.minFileSize` at the
  user. Twenty strings moved to the namespace the pages actually read, and a
  stale duplicate translation block was removed.
- **A paused wanted job came back after a restart.** Pausing
  `wanted_search` (or `wanted_scanner`) in Settings → System → Scheduler
  held only until the container restarted. Two paths revived it: the
  interval adapter resumed every job with a non-zero interval — and it runs
  on startup, not just on save — while the "search on startup" one-shot
  spawned its run thread without consulting the pause state at all. On an
  instance holding real translation credentials this meant billed work
  nobody asked for. A pause now survives restarts, and the startup one-shot
  respects it.
- **Health probe could flap the container.** The liveness probe is bounded, so
  a hung optional check (e.g. an unreachable Ollama host) can no longer push
  it past the Docker health-check timeout.
- **Pre-existing user sidecars are never hard-deleted**, and language codes are
  normalised on every destructive keep-language path.
- **Embedded extraction is gated and container removal is opt-in**, closing the
  data-loss paths found in the #159 audit.
- **Waveform audio loading** now shows a prominent state while audio extracts
  and draws, instead of appearing to hang.
- **Databases created before Alembic** get the new profile and series columns
  patched in at startup, so upgrades work on untracked databases too.
- **Score breakdown now accounts for every point.** The preferred-release-group
  bonus is included in the "why this score?" breakdown instead of being added
  silently, and the breakdown tooltip renders readable labels for the video
  codec component and all penalty-rule entries instead of raw keys.

## [1.9.4] - 2026-07-16

### Fixed
- **Slow first load of each settings page on low-power hosts.** The web UI's
  per-page code was served uncompressed and re-validated on every navigation,
  so on a NAS or Pi the first visit to each page downloaded a large raw chunk
  (the main bundle alone was ~476 KB) and felt like a multi-second stall.
  Static assets are now pre-compressed (brotli + gzip, ~77% smaller over the
  wire) and content-hashed files are cached immutably — pages load fast and
  subsequent navigation is instant.
- **Provider-popularity telemetry under-counted default installs.** The
  anonymous usage stat reported no providers for the common "all providers
  enabled" default, so the public chart only reflected manually-curated
  installs; it now reports the effective provider set. Anonymous, opt-in,
  off by default.
- **Log noise and log-view accuracy on low-power hosts.** Third-party
  libraries no longer flood DEBUG output that starved low-power CPUs, the
  Logs view's level-filter count is now correct, and the WebSocket log stream
  is skipped entirely when no client is connected.

### Changed
- **Anonymous usage payload extended (opt-in, GDPR-first).** When enabled, the
  telemetry now also shares coarse feature usage, environment, and size classes
  — all anonymous enums/buckets, never raw counts or identifiers. Withdrawing
  consent deletes the install's data. Off by default; nothing is sent without
  consent.
- **Pages open fast again on low-power hosts during wanted-search bursts.**
  On a NAS or Pi (Synology DS920+ class), opening any page while a wanted
  search ran could stall for up to ~20 s because the search pipeline
  saturated the CPU and every request carried avoidable overhead. The
  pipeline no longer repeats work per item — the wanted query is built once,
  guessit parses are LRU-cached, Tier-4 title matching uses rapidfuzz instead
  of an O(n) pure-Python scan, and AniList title lookups reuse a shared client
  with a result cache (hits and misses). The AniDB title index is built in a
  background job instead of on the search hot path, and provider-search
  workers scale to the host's core count while leaving headroom for the API.
  The Flask request path also does less per call: the UI-auth flag is cached
  instead of hitting the DB on every request, read-only scoring/preset/rotation
  GETs are response-cached with write-invalidation, and the log file is
  tail-read rather than fully decoded. Behaviour is unchanged — the app just
  does far less redundant work under load.
- **Lower standing load from the web UI.** The footer refreshes at 60 s
  instead of forcing a 10 s cadence app-wide, refetch-on-window-focus is off
  (mutations plus a `config_updated` WebSocket push keep data fresh), logs and
  budget use the WebSocket as the primary transport with polling only as a
  fallback, and log events are scoped to a room so only the Logs page receives
  them. One settings route also lost a redundant serial round-trip.

## [1.9.3] - 2026-07-16

### Fixed
- **Settings UI no longer freezes on every change.** Saving any setting
  (e.g. Items-per-Page) previously ran a full app-wide reconcile that
  unconditionally restarted the background scheduler, rewriting the
  APScheduler job store on every save (~2.5 s on a normal server, more on
  low-power NAS CPUs). Combined with per-keystroke autosave this made the
  settings page feel frozen for around 12 s. The scheduler now restarts only
  when a scan or search interval actually changes; unrelated saves are
  near-instant. The General settings inputs also debounce their autosave and
  no longer disable themselves mid-save.
- **Log level, log file and log format now persist and apply live.** Changing
  the log level (e.g. INFO to DEBUG), the log file path, or the log format in
  the UI previously snapped back to the environment default and never took
  effect without a container restart. These settings now persist across
  reloads and apply immediately, with no restart required.

### Changed
- **Config-save diagnostics.** A slow settings save now logs a per-phase
  timing breakdown so future latency issues self-diagnose in the logs.

## [1.9.2] - 2026-07-13

### Fixed
- **Subtitle repair could never restore AnimeTosho files.** The repair runner
  assembled the download request itself and passed nothing but the stored
  subtitle ID. OpenSubtitles resolves that ID server-side, but AnimeTosho
  downloads from a URL and was handed an empty one, so every AnimeTosho-sourced
  sidecar failed with "No download URL" — whether or not the provider was
  enabled. Rebuilding a stored ID into something downloadable is provider
  knowledge, so providers now answer it themselves; AnimeTosho derives its
  attachment URL from the ID and needs no extra API call to do it.

## [1.9.1] - 2026-07-12

### Fixed
- **The dry run could burn the whole daily quota for nothing.** A dry run
  downloads every file it checks — the same provider cost as the real run —
  but persists none of it, so whatever it checks gets downloaded again later.
  Yet the panel offered it unlimited: one click could process the entire
  library and spend the full daily allowance for zero progress. The dry run
  is now capped by a visible limit field (default 25), and the panel says
  plainly what both runs cost, that the dry run saves nothing, and that the
  real run remembers progress and resumes on its own.

## [1.9.0] - 2026-07-12

### Added
- **A quota-stopped repair run now finishes itself.** A sharp repair run spans
  several provider-quota days. Until now it simply stopped when the daily
  allowance ran out and waited for a human to restart it. The run now
  remembers where it stopped and resumes automatically the moment the
  provider's allowance resets (OpenSubtitles reports that moment; without it,
  the next UTC midnight is assumed) — repeating until everything is repaired.
  The repair panel shows the exact time the run will continue, and nothing is
  ever downloaded twice.

## [1.8.0] - 2026-07-12

### Added
- **Intact files are remembered.** The scan flags a file when the old pipeline
  moved its hash — which also happens when it merely normalised quotes or
  synced timings. A production dry run over 25 flagged files found only 1 with
  words actually missing; the other 23 were intact. Repair now records such
  files as *undamaged* and skips them on every future run, instead of
  re-downloading them and spending the daily provider quota to learn the same
  thing again.

## [1.7.3] - 2026-07-11

### Fixed
- **Repair proved the wrong thing, and so refused every file.** It required the
  re-downloaded original to hash to the value recorded at download time. But that
  hash is the hash of the file *as it was written back then*, and the
  normalisation chain that produced those bytes has changed since — so old files
  can never reproduce it. On the production library the hash matched **0 of 8**
  sampled files while the replay reproduced **5 of 8**, proving the downloads were
  right and only the gate was wrong.

  The proof is now the **replay**: the old buggy pipeline, applied to the
  original, must reproduce the file on disk exactly. That is the stronger claim —
  it establishes both that the original is the right one and that nobody has
  edited the file since. The recorded hash is kept only as a shortcut for the
  backup path, where it does hold (a `.bak` *is* the file as written).

  Because the processing pipeline is configurable and can be overridden per
  series, the replay now tries the combinations that were actually possible and
  accepts the first that reproduces the file exactly. Trying several widens
  coverage without weakening the proof.

- **Two refusal reasons collapsed into one honest one.** A failed replay cannot
  distinguish "you edited this file" from "the provider changed the file" —
  claiming otherwise was a guess. Both now report as *unprovable*, and the file is
  left alone either way.

## [1.7.2] - 2026-07-11

### Fixed
- **Repair refused every real file.** `save_subtitle()` does not store a download
  as it arrives: it sanitises it, runs the B5 repair pass over it, writes *that*,
  and records the hash of *that*. So the pristine hash in `subtitle_hashes` is the
  hash of the **normalised** content — while repair re-downloaded the **raw**
  provider bytes and compared those. Every file came back `provider_changed`,
  which is the safety gate correctly refusing to overwrite something it could not
  prove. Nothing was ever written or damaged.

  Both paths now go through one function (`subtitle_normalise`), so the download
  path and the repair path cannot drift apart again.

## [1.7.1] - 2026-07-11

### Changed
- **The data-loss notice now leads to the repair tool.** It still told people a
  repair tool was "in the works" — it exists as of 1.7.0. The notice says so, and
  a single click takes them to Settings → System → Subtitle repair. The
  acknowledgement is re-issued once, so everyone who dismissed the old wording
  sees the new one; otherwise they would never learn their library can be fixed.

### Fixed
- **The jump into the repair section landed in the wrong place.** The sections
  above it load lazily and grow *after* the jump, pushing the target back out of
  view. The page now re-anchors until the layout settles.

## [1.7.0] - 2026-07-11

### Added
- **Subtitle repair** — restores the subtitles the pre-1.6.6 HI-removal bug
  damaged. The words it deleted are not recoverable from the damaged file, so
  repair fetches the pristine original back. Nothing is ever overwritten on a
  hunch; every repair clears three gates:

  1. **The original must be provable.** `save_subtitle()` records the SHA-256 of
     the pristine provider bytes *before* the pipeline runs, so a stored hash
     that disagrees with the file on disk means the pipeline rewrote it — and
     that hash identifies the original beyond doubt. A re-download (or a backup)
     is only accepted if it hashes to it.
  2. **The damage must be reproducible.** A frozen copy of the buggy pipeline is
     replayed over the original; the result must equal the file on disk. If it
     does not, a human edited the file, and repair leaves it alone.
  3. **The write is atomic** and recorded, so no file is ever repaired twice.

  A pristine `.bak` is preferred over a download: `apply_mods` backs the sidecar
  up before editing it, so where that backup survived it *is* the original — and
  the hash proves it. Those repairs cost no provider quota at all.

  **The sync is preserved.** The damage was purely textual, and the file on disk
  has since been synced to the video, so its timings are better than the
  provider's. The pristine text is transplanted onto the synced timings, and the
  cues the old pipeline deleted are rebuilt via the time model fitted from the
  cues that survived. Nothing is re-synced, nothing is lost.

  Provider quota is respected — the run stops cleanly when the daily allowance is
  spent and resumes where it left off. Available under Settings → System →
  Subtitle repair, and via `GET /api/v1/repair/scan`, `POST /api/v1/repair/run`
  and `GET /api/v1/repair/status`. Scanning costs nothing: it is a local hash
  comparison.

## [1.6.6] - 2026-07-11

### Fixed
- **HI removal deleted ordinary words from non-English subtitles (data loss).**
  Hearing-impaired cleanup shipped an English interjection word list ("Um",
  "Uh", "Eh", "Nah", "Ah", "Oh", "Hmm", ...), compiled it into a bare
  `(?:...)` substitution and cut every occurrence out of the subtitle text
  — in **every** language, anywhere in a sentence. In German those are ordinary
  words: "um" is one of the most common prepositions, "eh" means "anyway", "nah"
  means "near". A downloaded German subtitle came back with all 8 occurrences of
  "um" removed, each leaving a double space behind:

      "darf ich dich um eine Sache bitten?"  ->  "darf ich dich  eine Sache bitten?"

  Interjection stripping has been **removed outright**, not patched. A word list
  cannot be made safe across languages, and Bazarr — via Subzero, the reference
  implementation — never had one: HI removal targets *structural* markers
  (brackets, music symbols, speaker labels), never linguistic ones. Only
  subtitles downloaded while HI removal was enabled are affected; they must be
  re-downloaded to be repaired. A one-time in-app notice explains this.
- **HI removal deleted whole capitalised sentences.** Any line where
  `text == text.upper()` was dropped, and punctuation is immune to `.upper()` —
  so fully capitalised *sentences* counted as all-caps HI markers. This silently
  removed anime song lyrics (OP/ED karaoke is conventionally typeset in caps)
  and capitalised dialogue. The rule now follows Subzero's `HI_all_caps`: only
  capitals, spaces and `-_&+` qualify, so a capitalised line carrying a comma or
  a question mark is recognised as a sentence and kept. Subzero's
  `only_uppercase` guard is honoured too — a subtitle that is capitalised
  throughout is a typesetting style, not a stream of markers.
- **HI removal stripped every ASS override tag off the cues it edited.** It read
  `event.plaintext` (which drops `{...}` blocks) and wrote the result back into
  `event.text`, so positioning (`n8`, `\pos`), italics and karaoke vanished
  from any ASS cue the pipeline touched. Override blocks are now masked out
  before the HI patterns run and restored afterwards.
- **Processing backups were re-created from already-damaged files.** The `.bak`
  is a single-slot undo, written only when none exists — but the check looked at
  the canonical `.sublarr/backups/` path alone. After backups moved there, every
  pre-migration file looked un-backed-up, so the "pristine" copy was recreated
  from a file the pipeline had already mangled, destroying the only record of the
  original. It now uses `find_existing_bak()`, which knows both locations.

## [1.6.5] - 2026-07-09

### Fixed
- **DeepL translation could hang indefinitely** — the DeepL SDK's own
  retry/backoff has no reliable upper bound, and under concurrent load a
  request could stall forever, blocking the translation queue for minutes.
  Calls now run under a 60-second timeout and a concurrency slot, so a
  stuck request is abandoned instead of blocking subsequent work.
- **Retranslated items stayed stuck in "wanted" status** — the
  `/retranslate` endpoint resolved translation jobs but never updated the
  source wanted item, so successfully retranslated items never left the
  wanted list. It now finalizes the wanted item the same way the
  batch-translate path already did.
- **Wanted search ignored local subtitle sidecars already on disk** —
  items with a source-language sidecar file were subject to the same
  provider rate-limit backoff as items with no local material at all,
  even though translating the sidecar needs no provider call. These items
  are now translated directly, skipping the backoff wait entirely.
- **API key bootstrap failed over LAN when UI login is disabled** —
  `/auth/bootstrap` only worked from localhost or an authenticated
  session; when authentication is disabled, the frontend now establishes
  a session first so bootstrap succeeds from any host on the network.
- **Preview failed for translated, manually uploaded, transcribed, and
  combined subtitles** — History's preview button reconstructs the
  subtitle path assuming the stored path is the video, but these four
  sources stored their own generated subtitle path instead, producing a
  double-suffixed path that didn't exist on disk. All sources now store
  the video path consistently.
- **Batch re-translation left no record in History** — `/retranslate/batch`
  called the translation engine directly and skipped the bookkeeping step,
  unlike single re-translation and the automatic wanted-search paths, so a
  successful batch run produced no History entry at all.
- **Batch re-translation never cleared the "outdated" flag** — after a
  successful `/retranslate/batch` run, items kept reappearing as outdated
  because their config hash was never written back, so the outdated count
  never decreased. Each re-translated job is now refreshed like the
  single-item path.
- **"What's New" dialog flickered on fresh installs** — it appeared for a
  frame before the first-run wizard took over; it now waits until the setup
  status is known.
- **A wrong or missing encryption key no longer bricks startup** — if the
  database is restored or moved without its `.encryption_key` file, config
  values that can't be decrypted are treated as unset (the setting falls back
  to its default and the failure is logged) instead of crashing the app during
  boot.

### Added
- **Translations now have their own History category** — machine-translated
  subtitles previously showed up lumped under Downloads with no way to
  filter them out; they now get a dedicated "Translations" tab.
- **Anonymous usage statistics (opt-in, off by default)** — Sublarr can now
  share anonymous, aggregate usage data (version, platform, active providers,
  a coarse library-size bucket — never IP addresses, paths, or titles) to help
  prioritise development. You're asked once via a one-time prompt, and the
  toggle also lives in Settings → About; it stays off unless you opt in, can be
  turned off any time, and can be redirected or fully disabled with
  `SUBLARR_STATS_ENDPOINT`.
- **Startup warning for slow storage** — when the SQLite database sits on a
  microSD card or a network share (the most common cause of a sluggish
  instance), Sublarr now logs a warning at startup recommending an SSD or
  PostgreSQL.

## [1.6.4] - 2026-07-05

### Fixed
- **Scheduled wanted search could silently stall on a large backlog** —
  the eligibility check (backoff window, search-attempt cap) ran on an
  already-truncated batch of the oldest-searched items, so items that were
  actually due for a re-check could be excluded purely because slightly
  more recently-searched items filled up the per-run batch first. The
  eligibility check now runs across the full candidate pool before the
  per-run limit is applied, so due items are never starved by unrelated
  backlog ordering.

## [1.6.3] - 2026-07-05

### Fixed
- **`mt_on_original_found` and `mt_min_original_score` are now actually
  configurable** — these profile fields (added with the provisional-MT
  re-seek job) were fully implemented on the backend but had no reachable
  API or UI control, so every profile stayed on the "notify" default
  regardless of intent. Both are now exposed on the language profile create
  and update API and have a Settings UI control (visible once "Keep seeking
  the original" is enabled on a profile).

## [1.6.2] - 2026-07-05

### Added
- **Provisional machine-translation now actively seeks the human original** —
  when a profile keeps a machine-translated subtitle provisional
  (`mt_keep_seeking_original`), a new scheduled job (`mt_reseek`) periodically
  re-searches it in original-only mode (no re-translation). When a genuine
  provider/embedded original is found, the profile's `mt_on_original_found`
  setting decides what happens: `auto_replace` installs the original and
  trashes the superseded machine translation automatically, while `notify`
  raises a pending-review entry that can be approved (install the original)
  or rejected (keep the machine translation and stop re-checking it) from
  a review panel on the Wanted page. A machine translation can also be pinned so it is never
  auto-replaced or re-checked, regardless of the profile setting.

## [1.6.1] - 2026-07-05

### Added
- **Multi-language auto-translate source** — the missing target subtitle is now
  translated FROM whatever source subtitle actually exists (any language),
  instead of only the configured source language. Sublarr picks the best
  available source across embedded tracks, external sidecars, and provider
  search (which can try several source languages), sets the correct translation
  direction from the real source language, and honours the per-profile source
  language. Configurable via Settings → Automation → Post-Processing (two
  toggles: "Translate From Any Source Language" and "Provider Multi-Language
  Source Search") and the `/config` API (candidate source-language list
  included).

## [1.6.0] - 2026-07-05

A large feature release: combined subtitles, side-by-side sync-compare, a full
statistics page, provisional machine-translation, reverse-proxy SSO, and
encryption at rest — plus a broad round of PostgreSQL-correctness and
standalone-mode fixes surfaced by staging against a copy of production.

### Added
- **Combined / bilingual subtitles** — compose two per-language sidecars into one
  bilingual file (ASS overlay with configurable positioning, or stacked SRT),
  on-demand from the episode menu or automatically per language profile. Uniquely,
  a missing language can be generated via the translation stack and then combined.
  Combined files stay editable in the editor.
- **Side-by-side sync-compare** — preview a subtitle sync against the video
  (ffsubsync/alass) without overwriting the sidecar, see the per-cue timing diff,
  and choose which result to keep.
- **Statistics page** — a full analytics page (library, subtitles, translation,
  providers, system, and daily trends) backed by a rollup table + scheduler job,
  with a time-range selector.
- **Manual subtitle upload** — hand-drop a `.srt/.ass/.vtt` for an episode or movie.
- **Provisional machine-translation** — a Sublarr-produced translation can be
  flagged `machine_translation` and kept provisional while Sublarr keeps seeking a
  human original, per language profile (with a UI toggle).
- **Reverse-proxy header auth** — trust `Remote-User` / `X-Forwarded-User` from a
  trusted proxy for Authelia / authentik SSO.
- **Encrypted API keys at rest** — provider keys are Fernet-encrypted in the database.
- **What's-New wizard** — per-version release highlights, re-openable from About.
- **Editor fullscreen toggle** — `f` / `Esc` in the subtitle editor.

### Fixed
- Standalone series-detail now lists every episode from the series folder on disk
  instead of the transient wanted-items table, so a fully-satisfied series no
  longer shows "no episodes".
- A standalone-scan database race (a concurrent-delete `StaleDataError`) is
  recovered instead of poisoning the shared session and emptying the scan.
- The Statistics aggregate and its export no longer return 500 on PostgreSQL
  (SQLite-only SQL made dialect-neutral; `AVG()` Decimal coercion).
- Subtitles are written world-readable (`0644`) — uploads, combined files, and
  provider downloads are no longer unreadable by the media server.
- Batch re-translation flags its output as a machine translation and resolves the
  wanted item per profile; the per-profile keep-seeking flag is settable via the API/UI.
- Episode-level actions (upload, combine, tracks) work for TV episodes on
  standalone installs without Sonarr.
- The orphaned-subtitle scan no longer flags valid sidecars whose filename uses an
  unrecognised modifier, and the subtitle-`.bak` cleanup rule is now usable.
- A daily-stats upsert race under parallel search workers (which affected
  PostgreSQL / production too).
- CI now runs the backend suite on the shipped Python (3.12), a services→routes
  layering violation is resolved, and dependencies were refreshed.

## [1.5.0] - 2026-07-02

### Added
- **Translation queue can be cleared from the UI** — queued translation
  jobs get a cancel button and the Activity → Translations tab a
  "Clear queued" action, backed by `DELETE /api/v1/jobs/{id}` and
  `POST /api/v1/jobs/clear-queued`. A guard re-checks the job status
  before execution, so cancelled jobs can never start; this also cleans
  up jobs orphaned by container restarts.

### Fixed
- **Dashboard no longer contradicts itself** — the header status pill
  and the footer automation status now derive from one shared source
  (scheduler jobs + live scanner state) with a new "partially paused"
  state and tooltips naming the paused jobs. Provider health dots
  reflect connectivity instead of the lifetime download-conversion rate
  (now a separate, tooltipped figure), the hidden 7-provider cap is
  gone, the success-rate tile is labeled as translation success (30d),
  and the activity feed no longer labels lifetime counts as "today".
- **Interface language setting is applied again** — the stored
  `interface_language` setting and the rendered language could silently
  differ (the setting said German while the UI showed English). The
  setting now applies on load, the Settings dropdown switches
  immediately, the sidebar toggle persists to the setting, and the
  selector offers only the actually translated languages (DE/EN).
- **Broken characters in the English UI** — 49 double-encoded strings
  (mojibake such as "1Ã—" and "â€"") in the English locale were
  repaired, and two German leftovers in the EN locale translated.
- **Mobile layout** — the dashboard stacks into one column with a 2×2
  stats grid, and the settings sub-navigation collapses on phones
  instead of squeezing the content to an unusable sliver.
- **Wanted page** — the duplicate page header is gone, the header count
  and the "Total Wanted" card now report the same number, and a failed
  list fetch shows a retryable error instead of an empty list (the
  Library page got the same error state).
- **Series detail and library cards** — series with specials no longer
  open on a fileless Season 0 (season 0 is labeled "Specials", the
  season-count tag is translated), and the library card badges got
  tooltips explaining the missing count and the coverage score. Numbers
  and provider names now render consistently across dashboard and
  history.

## [1.4.0] - 2026-06-30

### Added
- **Translation backend is now selectable in the UI** — a global default backend
  (with an optional single fallback) on Settings → Translation → Backends &
  Glossary, plus a per-profile override on Languages & Profiles. Profiles inherit
  the global default unless overridden. Previously the backend was a DB-only field
  with no UI, so configuring e.g. DeepL never changed which backend was actually
  used.
- **Dubtitle Detection settings UI** — the dubtitle keys (detection,
  verify-on-download, minimum score/margin, auto cue floor) are now
  configurable under Settings → Subtitles → Stream Management instead of being
  config/env-only. The two dubtitle API endpoints are now documented in OpenAPI.

### Fixed
- **Translation ran but silently produced nothing** — Queued translation jobs
  never executed. The job queue defaulted to Redis/RQ, which needs a separate
  worker process the single-container deployment does not run, so jobs sat in
  "queued" forever; and the in-process fallback ran jobs without a Flask app
  context, so the first DB access raised "working outside of application
  context". The in-process queue is now the default and runs each job inside an
  app context, and an RQ backend with no worker is logged loudly at startup.
  Separately, a language profile with an empty backend and empty fallback chain
  selected no backend at all ("All backends failed. Last error: None"); empty
  profile values now fall back to Ollama and the error names the real cause.
- **Cloud translation backend cards crashed the settings page** — Expanding the
  Claude, Gemini, DeepSeek, Mistral, ChatGPT, Azure Translator or MyMemory card
  threw "toLowerCase of undefined" and broke the whole Translation tab, because
  those backends declared their config fields with `name` instead of the
  contracted `key`. The field descriptors are fixed and the UI degrades
  gracefully on a bad descriptor. Backend help tooltips are no longer clipped
  at the card edge.
- **Translation backend credential overwrite** — saving a configured backend
  without re-typing its key overwrote the stored secret with the mask token
  `***`; masked password fields are no longer re-sent on save.
- **Translation could not be re-enabled after disabling** — the disabled state
  is stored as the string `'false'`, which the UI mis-read as "enabled"
  (`Boolean('false')` is true), hiding the enable control. It now compares
  explicitly so disable → re-enable works.
- **Backend config field types** — Ollama's `use_chat_api` (checkbox) and
  `system_prompt` (textarea) rendered as plain text inputs; they now render
  correctly, and translation numeric inputs guard against NaN and clamp to range.
- **Translation settings i18n** — the beta banner, enable/disable controls and
  several help texts were hardcoded German/English; they are now fully
  translated (DE + EN).
- **Translation could not be enabled from the UI** (#151) — the Translation
  settings group was hidden from the settings navigation until translation
  was already enabled, and the only enable control lived on a settings
  overview screen that is no longer reachable. Translation is now always
  listed in the settings navigation, and its page shows an explicit
  "Translation aktivieren" button (plus a disabled-state hint) when
  translation is off, with the Disable danger zone shown only when it is on.
- **Reasoning-model output leaked into translations** — Ollama responses from
  reasoning models (qwen3, deepseek-r1) carry a `<think>…</think>` block that
  was written straight into the translated subtitle. It is now stripped before
  the translation is parsed, for both the generate and chat APIs.
- **Dead "not implemented" branch** — the standalone status endpoint no
  longer advertises a 501 response for a manager that has long existed.

### Added
- **Dub-audio verification on download (opt-in)** — with
  `dubtitle_verify_on_download` enabled, a downloaded English subtitle is
  scored against the English dub audio before being kept; a confident
  mismatch is kept but flagged in the logs. Off by default, and it falls
  back to "keep" whenever Whisper or dub audio is unavailable, so it never
  blocks a download.

### Removed
- **Never-enforced notification content filters** — the notification
  settings API no longer accepts or stores per-content `{field, operator,
  value}` filters, which were persisted but never applied. Event-type
  include/exclude filters are unchanged.

### Changed
- **Subtitle-sync docs** now list only the two real engines (ffsubsync,
  alass); the never-built "nanosync" / "LLM-assisted" engines were removed
  from the documentation.
- **Streaming setting label** clarified — the bare "experimental" tag was
  replaced with a description of what the toggle does (HTTP-range streaming
  of the source video to the Waveform Editor).
- **OpenAPI cleanup `rule_type` enums** aligned with the rule types the
  backend actually accepts (added `signs_cleanup`, `foreign_tracks`, and
  others that were undocumented).

## [1.3.0] - 2026-06-22

### Added
- **Signs/forced subtitle removal** — A configurable cleanup level
  (off / signs / signs+forced / signs+forced+songs, default off) that
  detects and removes signs, forced and songs subtitle tracks — both
  external sidecars and embedded streams — using metadata plus
  cue-density analysis. It runs retroactively as a new (default-disabled)
  `signs_cleanup` cleanup rule with a dry-run preview, and going-forward
  whenever subtitles are extracted, so signs don't re-accumulate.
  Removals go to the trash and stay recoverable; a full dialogue track,
  or the last remaining subtitle of any language, is never removed.
  Configurable under Settings → Cleanup.
- **Subtitle Health** — A new detect-and-repair subsystem for subtitle
  content defects across embedded tracks and sidecars. Nine checkers flag
  problems like leaked ASS escape codes (literal `\N`), language mislabels,
  broken encoding, timing errors, format mismatches and control characters;
  matching fixers repair them with full, reversible backups and one-click
  rollback. Findings surface per episode in the track panel, per series via
  a bulk scan, and library-wide under Settings → System → Subtitle Health.
  A scheduled sweep can auto-apply the safe fixes. Each finding offers
  contextual actions — fix, strip the embedded track (remux), open the file in
  the editor, or dismiss an accepted advisory (e.g. a high-CPS timing warning).
  Embedded-track defects are automatically suppressed once a clean sidecar of
  the same language exists, so a fixed issue no longer reappears on every rescan.
  Accepted timing/CPS warnings can be dismissed for good, and a sidecar timing
  issue can be re-aligned to the audio directly from the finding.
- **Update banner** — A dismissible announcement bar notifies you when a
  newer Sublarr version is available; dismissals are remembered per version.

### Changed
- **Episode track panel — language-first subtitles + separate audio** — Embedded
  subtitle tracks and on-disk sidecar files (`.de.srt`, `.en.srt`, …) now appear
  together in one language-sorted Subtitles table (instead of a mixed list that
  hid sidecars), each with source-appropriate actions (extract / editor / convert
  / remove / set-default for embedded; editor / download / delete for sidecars).
  Audio tracks have their own table with a "Set default" control.

### Fixed
- **Cleanup re-walked its own trash** — The sidecar cleanup and orphan
  scan descended into the `.sublarr` trash subtree, re-processing
  already-removed files on every run — producing thousands of harmless
  "permission denied" warnings and tens of thousands of phantom
  "orphans" each night. The trash subtree is now excluded from both
  walks.
- **Corrupted SRT timecodes on download** — Every downloaded SRT/VTT
  subtitle had its `-->` timecode separator HTML-escaped to `--&gt;` by the
  content sanitizer, producing malformed timecodes that media players reject.
  The sanitizer now preserves the timecode arrow (and a leading BOM) while
  keeping full XSS protection on cue text. (Pre-existing since 0.15.2-beta.)
- **Subtitles unreadable by the media server after a fix/extract** — Files
  Sublarr wrote into the library could land mode 0600 (owner-only), so Emby/Plex
  (running as a different user) could not read them and playback failed. Written
  files are now group/other-readable (atomic-write chmod + container umask).

## [1.2.0] - 2026-06-15

### Added
- **Automatic dubtitle detection** — Sublarr now detects the dubtitle
  automatically instead of only on demand. A background sweep classifies the
  English tracks and caches the result in a new `dubtitle_detections` table, so
  the episode track panel shows the detected dubtitle immediately on open
  without re-probing. Tier-1 heuristics were hardened (margin gate + minimum
  cue-count floor) to reduce false matches among multiple English tracks.

### Fixed
- **App-wide styling broken on the Docker image** — A global CSS reset declared
  outside Tailwind's cascade layers silently overrode every spacing utility
  (padding, margin, gaps) across the whole app, leaving forms and pages
  unstyled. The reset now defers to Tailwind's layered Preflight, restoring
  correct spacing everywhere. (#148)
- **White patches in dark mode** — The page background could fail to apply,
  letting the browser's white canvas show through panels in dark mode. Base
  element styles are now emitted reliably so the dark background always paints.
- **First-run profile selection** — Picking a profile other than the
  recommended one now visibly deselects the recommended card; the highlight
  used to stick to both.
- **Noisy WebSocket errors in the browser console** — The frontend tried to
  open a native WebSocket the backend never supported, failing the handshake on
  every page and spamming the console before falling back to long-polling. The
  client now uses long-polling directly. (#148)
- **Initial password rejected unexpectedly** — The setup form accepted
  passwords the backend then refused (frontend required 4 characters, backend
  12). The minimum is now a consistent 8 characters across the UI and API.
  (#149)
- **Providers settings page errored on SQLite** — `GET /api/v1/providers/stats`
  returned a 500 (`can't compare offset-naive and offset-aware datetimes`) on
  SQLite installs because cached-entry timestamps were compared without
  normalising timezones. Naive timestamps are now treated as UTC. (Postgres was
  unaffected.)
- **First-run wizard didn't fully apply the chosen profile** — The provider
  budget safety margin prescribed by each profile (light/balanced/aggressive)
  was silently dropped because the field wasn't declared in settings, so the
  budget manager always used the default. The field is now persisted.
- **Settings reset to defaults after completing the wizard** — Finishing the
  first-run wizard reloaded settings without the database overrides, briefly
  resetting all UI-configured values to defaults in memory until the next
  config write or restart. The wizard now reloads with the full config.

## [1.1.0] - 2026-06-14

### Added
- **Dubtitle detection & selection** — Anime files often bundle several
  English subtitle tracks (fansub, dubtitle/CC, signs & songs) all tagged
  "eng", so viewers watching the English dub get fansub subs that don't match
  what's spoken. Sublarr can now identify the dubtitle specifically. A cheap
  heuristic pass classifies each English track (signs/forced, SDH/CC, cue
  density, characters-per-second, overlapping cues); when several full-text
  English tracks remain ambiguous, it samples the English dub audio with
  Whisper and scores each subtitle's wording against what's actually spoken —
  the closest match above the threshold is flagged as the dubtitle. Per-track
  match scores are surfaced in the episode track panel and nothing is applied
  automatically (suggest-then-confirm). A "fetch, then verify" helper can also
  score a downloaded English subtitle against the dub audio. Off by default
  (`dubtitle_detection`); also available on demand per episode.

## [1.0.1] - 2026-06-14

### Fixed
- **Trash backups now auto-pruned reliably** — The scheduled cleanup job ran
  on a weekly interval that never fired dependably on a frequently restarted
  container, so the 7-day backup-retention rule never executed and pre-remux
  video backups piled up (113 GB observed in production). Cleanup now runs on
  a fixed daily schedule (03:45) and a one-time reconciliation migrates the
  stale job on upgrade. Retention itself is unchanged (7 days).
- **Large video files no longer time out during remux and subtitle sync** — A
  hardcoded 600-second subprocess limit false-failed big files (e.g. a 25 GB
  Remux movie) on every cleanup cycle. Timeouts now scale with file size (up
  to 60 minutes), so foreign-track stripping and ffsubsync finish on large
  media instead of being left untouched.

### Changed
- **`wanted_search` search window raised to 30 minutes** — Searching thousands
  of wanted items across rate-limited providers could exceed the previous
  15-minute ceiling on high-latency days. Per-request HTTP timeouts already
  prevent a single hung provider from stalling the whole sweep.

## [1.0.0] - 2026-06-13

Sublarr 1.0 — first stable release. The core subtitle pipeline (search,
ASS-first scoring, download, Sonarr/Radarr integration, standalone mode,
waveform editor and sync tools) is considered stable for everyday use.
LLM translation remains experimental.

### Added
- **Complete UI internationalization** — the remaining ~360 hardcoded interface strings (toasts, dialogs, labels, tooltips) now flow through the i18n system; the entire UI is available in German and English with full de/en key parity.

### Fixed
- **Raw translation keys in several panels** — fixed namespace-binding bugs where dropdowns and table headers (series processing override, event/system hooks, integrations, translation backends, sync preview) could display raw i18n keys instead of translated text.

### Changed
- **Multi-arch image** — the 1.0.0 image ships for `linux/amd64` and `linux/arm64`, enabling ARM hosts (Raspberry Pi) and Unraid Community Applications on ARM.

## [0.95.2-beta] - 2026-06-12

### Security
- **Stream URLs no longer carry the API key** — `/media/stream` now uses a path-scoped, short-lived HMAC stream token (6 h) requested via `POST /media/stream-token`, instead of embedding the API key in the URL where it could leak through logs, history or referrers.
- **Bounded background execution** — the roughly twenty unbounded `threading.Thread` spawns across route handlers are replaced by a shared, size-capped executor (`SUBLARR_BACKGROUND_WORKERS`, default 8) that is drained cleanly on shutdown, preventing thread exhaustion under load.
- **Atomic subtitle writes** — subtitle saves now write to a temporary file and atomically rename it into place, so a crash mid-write can no longer leave a partially written or corrupt sidecar.
- **Hardened inputs and responses** — SSRF validation on translate callback URLs (blocks decimal/hex-encoded IPs), a streaming size cap plus safe member reads on full-backup ZIPs, a strict Content-Security-Policy with no inline scripts outside `/api/docs`, `is_safe_path` enforcement on waveform extraction, subprocess-argument quoting across the remux/sync/OCR engines, and generic 500 responses that no longer leak internal error text or filesystem paths.
- **Configurable cookie and rate-limit security** — `SESSION_COOKIE_SECURE` and the rate-limit storage backend are now driven by environment/Redis configuration rather than hardcoded defaults.

## [0.95.1-beta] - 2026-06-10

### Fixed
- **Standalone watched-folder re-add** — Re-adding an existing watched-folder path hit the UNIQUE(path) constraint and returned HTTP 500; the upsert now updates the existing row in place instead of blindly inserting.
- **Six components crashed on render due to missing translation hooks** — The comparison-view close button, the episode score badge, the hook form modal, the Whisper model table, the API-key edit field and the statistics quality table referenced `t()`/`tc()` without declaring `useTranslation`, raising a ReferenceError when rendered.
- **Trash actions raised a TypeError on every toast** — The trash hooks called the non-existent `toast.success()`/`toast.error()`; all four trash mutations now use the actual `toast(message, type)` API.
- **Attention banner never appeared** — The dashboard banner read the wanted-items response from the wrong field and filtered on fields the API does not return; it now uses the real contract (`data`, `current_score`, `season_episode`).
- **Dashboard batch indicator stuck** — The quick-actions panel read `is_running` while the API returns `running`, so the batch-search spinner state never reflected a running batch.
- **Movie detail breadcrumb link dead** — The library breadcrumb used a `to` prop the component does not know; it now uses `href` and navigates again.
- **Notification history showed "Invalid Date" and an empty column** — The table read `timestamp`/`channel` while the API returns `sent_at`/`title`; the channel column was replaced by a title column (DE+EN).

### Security
- **Dependency CVE bumps** — `requests` 2.32.4→2.33.0 (CVE-2026-25645) and `python-dotenv` 1.0.1→1.2.2 (CVE-2026-28684). `npm audit fix` resolved the `socket.io-parser` (HIGH) and `ws` advisories, and `@lhci/cli` moved to devDependencies — the production npm audit is now clean (0 vulnerabilities).

### Changed
- **TypeScript 6 migration with real type-checking** — The frontend now compiles under TypeScript 6.0 and the CI type-check step actually checks all sub-projects (`tsc -b`); CI also runs on direct master pushes again. This is what surfaced the latent runtime bugs fixed above.
- **Docker frontend build stage upgraded to Node 26** (Dependabot).

## [0.95.0-beta] - 2026-06-10

### Added
- **Media-server refresh after subtitle changes** — Jellyfin, Plex and Kodi libraries are now refreshed automatically after a subtitle download or a foreign-track strip, so external players pick up newly written sidecars without waiting for a manual library rescan.

### Fixed
- **ffsubsync mis-lock rejection** — The subtitle sync sanity threshold default was lowered from 60s to 45s after a production bulk run surfaced a cluster of engine mis-locks at ±56–60ms, just under the old ceiling. Genuinely large offsets are still accepted, while the spurious near-ceiling cluster is now rejected and falls through to the next engine.
- **Foreign-track cleanup and track extraction no longer skip files with a phantom trailing segment** — The remux duration sanity check compared the container's reported duration, which a trailing subtitle track can inflate tens of seconds past the actual video. A subtitle-only remux then legitimately shrank the container to the real video end and was wrongly rejected, leaving the file uncleaned (e.g. Solo Leveling S01E12: container 1478s vs real video 1420s). The check now compares the video stream's own duration; a genuinely truncated video still fails.

---

## [0.94.0-beta] - 2026-06-09

### Added
- **Foreign-track cleanup rule ("Fremdsprachen-Tracks entfernen")** — A new cleanup rule that strips embedded subtitle tracks whose language is not on the keep-list (default German + English) from video files across the library. Available in Settings → Cleanup with a dry-run preview and manual or scheduled execution; originals are kept as restorable backups in the media trash directory. Closes the gap where provider-downloaded episodes never had their embedded foreign subtitle tracks removed (previously only the extract path did this).
- **Automatic foreign-track stripping after download** — Provider subtitle downloads now strip non-target embedded subtitle tracks automatically when foreign-track cleanup is enabled, instead of only on the extract path. A configurable always-keep language list (`cleanup_foreign_tracks_keep_languages`, default German + English) guarantees English survives even for a German-only download target.

### Fixed
- **Foreign-track cleanup no longer risks removing the target language** — The keep-set was compared as bare 2-letter codes against raw ISO-639-2 track tags (e.g. `ger`/`eng`), which could classify the target language itself as foreign and strip it. Language codes are now expanded to all known tag variants before comparison.

---

## [0.93.3-beta] - 2026-05-14

### Changed
- **Subtitle sync — throttled to one parallel job per process** — `ffsubsync` and `alass` previously ran two parallel from `/auto-sync/bulk` plus an inline auto-sync from every newly downloaded wanted-search subtitle. On a 24-core homeserver the combined CPU+IO spiked host load to 9+ and crowded out Plex / Home Assistant VM / qBittorrent. A module-level `BoundedSemaphore(1)` now serialises every sync subprocess across the Flask process so at most one engine runs at a time regardless of which route or worker called it (catches the UI bulk-sync, the legacy `wanted_search` auto-sync, and the new orchestrator path in one chokepoint). The command is prefixed with `nice -n 19` on Linux so the subprocess yields CPU to whatever else needs it. Bulk-sync wall-clock is longer but per-job duration is unchanged.

---

## [0.93.2-beta] - 2026-05-14

### Fixed
- **`sync_sanity_threshold_ms` is now enforced in the legacy sync path too** — The threshold introduced in 0.93.0-beta was only wired into `services.sync_engines.orchestrator`. The legacy `services.video_sync.sync_with_ffsubsync` path, which powers `/video-sync`, `/auto-sync`, `/auto-sync/bulk`, `wanted_search` and the CLI sync command, parsed the ffsubsync shift only after overwriting the destination sidecar and never compared it against the threshold. Mis-locks in the ±56-60s band therefore wrote `sync_job_runs` rows with `status='ok'` and corrupted the destination subtitle. Now the shift is parsed before any file is touched; if `|shift| > sync_sanity_threshold_ms` the function audits `status='rejected'` with reason `exceeds_sanity_threshold:Nms`, raises a new `SyncSanityThresholdError`, and leaves the sidecar intact. Mirrors the gate enforced at `services/sync_engines/orchestrator.py:70`. Two regression tests added.

## [0.93.1-beta] - 2026-05-14

### Fixed
- **Bulk auto-sync `scope=all` and `scope=standalone` returned HTTP 500** — `_bulk_videos_from_standalone` constructed `StandaloneRepository(db.session)` but `BaseRepository.__init__()` takes no positional arguments, so every call with these scopes raised `TypeError`. Workaround was `scope=library` (Sonarr only) or `scope=radarr` until this fix shipped.
- **Sync silently overwrote sidecars without writing an audit row** — `shutil.move` from `/tmp` to a bind-mounted `/media` fell back to `copy2`, whose `copystat` raised `PermissionError` on hosts with mismatched user/group ownership. The destination was already overwritten by `copyfile` at that point, but the exception prevented `_audit("ok")` from ever running — every successful sync looked failed in logs, no `sync_job_runs` row was written, and `/tmp` leaked the temp output. Replaced with explicit `copyfile + _safe_remove` so metadata is never touched. Applies to both ffsubsync and alass code paths.

## [0.93.0-beta] - 2026-05-12

### Added
- **Configurable sync sanity threshold** — Settings → Sync now exposes `sync_sanity_threshold_ms` (default 60000). Lower to 45000 to reject ffsubsync mis-locks where the engine catches the wrong reference section and reports a shift just under the previous hard-coded 60s ceiling. The orchestrator falls through to the next engine in the chain when the threshold is exceeded.
- **Bulk auto-sync: Radarr + standalone library coverage** — `POST /api/v1/tools/auto-sync/bulk` now accepts `scope=radarr`, `scope=standalone`, and `scope=all` in addition to `series` and `library`. Per-video sidecar walk queues a job for every matching `.{lang}.srt|ass` next to the video (was previously only the first match), with deduplication so re-runs and overlapping scopes do not double-queue. Response surfaces `videos_considered` and a `skipped[]` list with reasons.
- **Prometheus metrics for subtitle sync** — `sync_jobs_total`, `sync_jobs_duration_seconds`, and `sync_jobs_offset_ms` counters/histograms now bump alongside every `sync_job_runs` audit row. Scrape `/api/v1/metrics` for Grafana visibility into the bulk auto-sync flow.

### Fixed
- **Onboarding wizard: 12 bugs closed** — Form fields no longer lose focus on every keystroke (the inline `Field` component was re-mounting on each parent render). Language step now syncs `target_language_name` to the chosen language code. Progress bar exposes ARIA attributes for screen readers. Test buttons added under Sonarr / Radarr / TMDb / TVDB / Ollama. Switching between ARR-only and standalone setup modes no longer leaks orphan config keys into the saved payload. Mediaserver-instance UIDs are stable across re-renders so show-password toggles target the right row.
- **Path mapping in audio + OCR routes** — `/audio/extract` and `/ocr/extract` previously checked `settings.media_path_mapping`, a Pydantic field that does not exist (the real field is `path_mapping`). The check silently always failed and remote→local path translation never applied to these two endpoints. Both routes now call `config.map_path()` directly so the mapping takes effect.

## [0.92.7-beta] - 2026-05-12

### Fixed
- **Manual subtitle sync regained its audit trail and accurate `shift_ms` reporting** — Two regressions in the `/api/v1/tools/auto-sync` and `/video-sync` paths surfaced while re-syncing a series in prod. First, `_parse_ffsubsync_shift`'s regex no longer matched ffsubsync ≥0.4's `INFO     offset seconds: 22.960` output format (it still expected a trailing `s` literal that current ffsubsync no longer emits), so every API response reported `shift_ms=0` regardless of the real shift and `sync_job_runs.offset_ms` was stuck at 0 too. Second, the `ThreadPoolExecutor` worker that runs `sync_with_ffsubsync` / `sync_with_alass` had no Flask app context, so the audit-row write into `sync_job_runs` and the `post_processing.after_sync` trigger both logged "Working outside of application context" and swallowed silently — manual syncs left no audit trail and never fired post-processing hooks. The regex now handles legacy (`offset: 1.234s`, `estimated shift:`) and modern (`offset seconds: X.XXX`) formats; the worker is now wrapped in `app.app_context()` via a new `_submit_sync` helper that captures the live Flask app at submit time. Mirror fix in `services/sync_engines/ffsubsync_engine.py`.

### Tests
- 4 new regression cases in `test_video_sync.py`: modern ffsubsync output (positive/negative/zero), parser parity between the two duplicate implementations, worker `has_app_context()` assertion inside the patched executor scope, and route-level submit-receives-real-app check.

## [0.92.6-beta] - 2026-05-09

### Fixed
- **`format_upgrade` cleanup rule now resolves ISO language aliases (`ger` ↔ `de`, `deu` ↔ `de`, `german` ↔ `de`, etc.)** — Previously the rule indexed sidecars by `(dirpath, base_without_extension)`, so `Show.de.ass` and `Show.ger.srt` were treated as unrelated tracks even though both are German. The redundant `.ger.srt` stayed on disk forever. The rule now keys by `(video_base, canonical_lang, modifier)` and collapses every recognised tag-variant to its ISO-639-1 canonical via `normalize_language_code`. Modifier-aware: `forced`, `sdh`, `hi`, `cc`, `sign`/`signs` are part of the key so a `de.forced.srt` is never trashed in favour of a `de.ass` (different logical track, not a lower-quality version of the same one). Multiple inferior peers in the same logical-track bucket are all trashed at once. Same-format dedup within one canonical lang (e.g. two `.ass` files for `de` and `ger`) is intentionally out of scope — that's a future dedicated dedup rule. Cross-checked with Gemini cold-review.

### Tests
- 19 new regression cases in `test_format_upgrade_alias_2026_05_09.py` covering ISO alias resolution (`ger`/`deu`/`german`), modifier protection (`forced`/`sdh`/`hi`/`signs`), multi-peer trash, lone-inferior keep, untagged sidecar preservation, cross-language independence, `keep_format=srt` inverse pairing, dry-run safety, and the Akame ga Kill! S01E06 real-case (`de.ass` + `ger.srt` + `en.srt` → `ger.srt` trashed, others kept).

## [0.92.5-beta] - 2026-05-09

### Changed
- **Scheduler settings page redesigned to match the rest of Sublarr** — `/settings/system/scheduler` now groups the nine background jobs into three `SettingsSection` cards (Scanning, Metadata sync, Maintenance) using the same icon + accent-bg + border + padding the other settings pages already use. Each job collapses from a five-button card into a compact row with a colour-coded status dot, friendly translated name plus the technical `job.id` as a mono chip, the trigger label, last/next run, and a 1px stacked health bar that visualises the 7-day ok/error/timeout/missed split at a glance. "Run now" stays as a single primary button; Pause/Resume, Edit trigger, History, and Reset to default move into a kebab menu (more-vertical icon) with click-outside + Escape close. Reduces visual noise by ~70% per row and lets the user scan all nine jobs at a glance.

### Added
- New i18n keys (DE + EN) for category names, per-job friendly names + descriptions, the actions menu label, and the 7d health summary string.

## [0.92.4-beta] - 2026-05-09

### Fixed
- **Sonarr/Radarr quality-upgrade duplicates in `wanted_items`** — When Sonarr swapped a file via a quality-upgrade (e.g. `Show.S01E01.WEBRip-1080p.mkv` → `Show.S01E01.WEBDL-1080p.mkv`), Sublarr's `upsert_wanted_item` matched on `file_path + target_language + subtitle_type` and therefore inserted a fresh row for the new path while the old row was left orphaned. The search pipeline later flagged the orphan with `error="File not found on disk"` and `status="failed"`, so the UI showed the same episode twice — one `Gesucht` row for the new file plus one `Fehlgeschlagen` row per language for the old file. `upsert_wanted_item` now sweeps shadowed siblings transactionally: any row with the same logical entity (Sonarr episode / Radarr movie / standalone series+S/E / standalone movie) and the same `(target_language, subtitle_type)` but a different `file_path` is deleted when its file no longer exists on disk. Mount-blip defence: the prune only runs when the freshly-upserted file actually exists, so a brief NFS reconnect or Unraid share-reload can't wrongly drop legacy rows.

### Tests
- 7 new regression tests in `test_wanted_upsert_prune_2026_05_09.py` covering the quality-upgrade case, target-language separation, sibling preservation when both files exist, mount-blip safety, Radarr movies, and the no-logical-identity short-circuit.

## [0.92.3-beta] - 2026-05-09

### Security
- **Subprocess argv injection defence in remux + ffprobe (audit G8 + Gemini R1+R3)** — `_try_reflink` now passes `--` to `cp` before src/dst, and `run_ffprobe` wraps `file_path` with `_safe_arg_path`. A leading `-` in a media-file basename can no longer be parsed as a flag by either tool. Same defence the extract path already enforces for ffmpeg/mkvmerge.
- **`_resolve_trash_dir` rejects relative-path traversal (audit G3 + Gemini R2)** — An absolute `remux_trash_dir` on `/etc`, `/proc`, `/sys`, `/dev`, `/run`, `/boot`, `/root`, `/var/log`, `/var/run`, `/var/lib`, `/usr`, `/lib`, `/lib64`, `/sbin`, `/bin` falls back to `<media>/.sublarr`. Relative settings like `../../../etc` used to be `os.path.join`-ed and returned unchecked; the resolver now `is_safe_path`-validates the joined path.
- **Path-boundary check in `POST /cleanup/orphaned/delete` switched to `is_safe_path` (Gemini R6)** — Replaced the platform-specific `startswith` boundary with the canonical `is_safe_path(file_path, base_dir)` helper used everywhere else in the codebase.
- **Defence-in-depth boundary on `POST /wanted/<id>/extract` (audit E1-1)** — `_validate_extract_target` now runs `is_safe_path` against `wanted_items.file_path` before forking ffmpeg/mkvmerge, preventing an attacker-controlled DB row from steering subprocess at `/etc/anything`.
- **`extra_media_paths` validates each entry (audit C2-7)** — `old_subtitle_baks` used to walk every comma-separated entry verbatim; a typo like `extra_media_paths=/etc, /proc` would steer the cleanup walker into privileged paths. Each entry is now refused if it lands on a forbidden root and required to be a directory.

### Fixed
- **Cleanup data-loss class — recoverable trash by default (audit C0-1 + E1-2)** — Every cleanup executor (`language_filter`, `format_upgrade`, `orphan_files`, `orphan_db`) and `POST /cleanup/orphaned/delete` now move files to `<media>/.sublarr/trash/<date>/` instead of hard-deleting. Hard-delete is still available via an explicit `permanent_delete=true` opt-in. The previous behaviour silently destroyed any file that matched the rule; an admin who set up a rule with the wrong `keep_languages` list would have lost every other language sidecar with no recovery path.
- **Empty `keep_languages` aborts language_filter (audit C0-2)** — A misconfigured `keep_languages=[]` would previously cause the executor to walk the media tree and treat every sidecar as foreign, deleting them all. The executor now refuses to run when `keep_languages` is empty after normalisation.
- **Mount-blip mass-delete defence in cleanup executors (audit C0-3)** — Every executor now `os.stat`s the configured `media_path` first and aborts on `OSError`. A brief NFS reconnect, Unraid share-reload, or USB disconnect can no longer make a fully-mounted library look empty and trigger a wholesale wipe. Mirrors the standalone-S0-1 fix.
- **Atomic ffmpeg extraction (audit G5 + G12)** — `extract_subtitle_stream` used to pass `output_path` straight into `ffmpeg -y`, which writes incrementally to the destination. A crash, timeout, or ENOSPC mid-write left a partial sidecar at the final location that downstream code treated as a complete file. Extraction now writes to a same-directory tempfile, refuses zero-byte output, and `os.replace`s into place only on `returncode == 0`.
- **Atomic subtitle-repair write (Gemini R4)** — The post-extraction subtitle repair pass used to write the repaired bytes directly to the live sidecar with `Path.write_bytes`. A crash or ENOSPC mid-write would have truncated the freshly-extracted file with no trash backup to recover from. The repair pass now writes to a same-directory tempfile and `os.replace`s into place.
- **`_make_backup` no longer falls back to a sibling `.bak` (audit G7)** — When the configured trash dir was unreachable (read-only mount, missing parent), the helper used to write `<original>.bak` next to the original. That hid configuration problems behind a "recovery copy next to your video" UX surprise. Failure now raises `RemuxError` and the caller aborts the destructive remux swap.
- **Untagged sidecars no longer mis-classified as foreign (audit C1-1)** — `_detect_sidecar_language("Movie.S01E01.ass", "Movie")` used to return `"s01e01"` because the parser regex matched the dotted token before the extension. The parser now validates its result against `_REVERSE_LANGUAGE_TAGS` (the canonical whitelist of language codes) and returns `None` when no recognised tag is present, so untagged sidecars are kept as-is by every cleanup executor.
- **Concurrent rule execution serialised (audit C1-4)** — Scheduler tick + manual `POST /cleanup/rules/<id>/run` clicks used to race; both walked the file system simultaneously, both queued the same files for deletion, and `cleanup_history` collected `IntegrityError` noise. Rule execution is now guarded by a non-blocking module-level lock; a second concurrent attempt fails fast with HTTP 409 + `CleanupBusyError` instead of stacking up.
- **TOCTOU race on `POST /wanted/batch-extract` busy flag (Gemini R5)** — The route used to check `_batch_extract_state["running"]` inside its lock but only set the flag inside the background thread, leaving a window where two concurrent POSTs could both pass the busy check and start two parallel extract threads. The flag is now flipped synchronously inside the same lock block.
- **`batch_extract` enforces a 5000-item hard cap and skips items with existing sidecars (audit C2-4 + C2-5)** — A 100k-element `item_ids` POST would tie up the worker thread + DB session for hours. The cap aligns with the ffprobe `batch_probe` cap, and the route additionally filters items whose `existing_sub` is already a sidecar (re-extracting wastes ffprobe + ffmpeg time and races with provider downloads).
- **Symlink-cycle defence in cleanup walks (audit C2-1)** — `_safe_walk` follows symlinks with `(st_dev, st_ino)` cycle tracking, preventing infinite loops on crafted directory trees while still letting users follow legitimate library-path symlinks.
- **`orphan_files` shares the canonical orphan-detection (audit C1-3)** — The executor used to scan with its own ad-hoc walk that disagreed with `dedup_engine.scan_orphaned_subtitles` on edge cases (extension whitelist, video-pair detection). Both code paths now go through `scan_orphaned_subtitles`.
- **Batch DB orphan delete (audit C2-2)** — `execute_orphan_db` used to call `delete_by_path(p)` once per missing row (N+1 queries on a typical 50k-entry library). It now collects every missing path and issues a single chunked `delete_by_paths` call.
- **Auto-translate worker pushes app context (audit C2-3)** — `_translate_async` reads the language profile and writes `translation_events` via the SQLAlchemy session, so it must run inside a Flask app context. The previous version raised `RuntimeError: Working outside of application context`, which the catch-all silently dropped, killing the auto-translate flow.
- **Foreign-track cleanup logs failure classes (audit G13)** — The post-extraction foreign-track cleanup used to mask every failure under one `except Exception` with a generic warning, hiding persistent problems (mkvmerge missing, read-only mount, ENOSPC) behind one-line entries that looked like transient blips. The handler now distinguishes `FileNotFoundError`, `PermissionError`, `OSError`, and `RemuxError` — each at the appropriate log level.

### Tests
- 25 new regression tests in `test_extract_cleanup_audit_2026_05_09.py` covering G3, G5, G7, G8, C0-1, C0-2, C0-3, C1-1, C1-3, C1-4, E1-1, C2-2, C2-4, C2-7 and the Gemini follow-ups R1, R2, R3, R5, R6.

## [0.92.2-beta] - 2026-05-09

### Security
- **Forbidden-root blocklist on `POST/PUT /standalone/folders` (audit S0-2)** — Watched-folder paths are now validated against a blocklist (`/`, `/etc`, `/proc`, `/sys`, `/dev`, `/run`, `/boot`, `/root`, `/var/log`, `/var/run`, `/var/lib`, `/usr`, `/lib`, `/lib64`, `/sbin`, `/bin`) before being persisted. Even on a single-tenant homelab API a typo like `path: "/"` would have walked the entire container with `followlinks=True`; the validator now refuses obvious system roots and additionally soft-flags any folder outside the configured `media_path` for visibility. Cross-platform path normalisation handles Windows + POSIX uniformly.

### Fixed
- **`POST /standalone/scan/<folder_id>` was a dead endpoint (audit G1)** — `launch_folder_scan` called `scanner.scan_folder(folder_path)` but `StandaloneScanner` only exposed the private `_scan_folder(folder: dict)`. Every per-folder rescan request returned `202 Accepted` while raising `AttributeError` inside the worker thread, which the catch-all swallowed and logged as ERROR. The UI's "Rescan this folder" button has been silently broken since the manager refactor. New public `scan_folder()` accepts both a path string and a folder dict.
- **Mass-delete on transient mount-loss (audit S0-1)** — `_cleanup_stale_series` and `_cleanup_stale_wanted` walked the standalone DB and removed any row whose `folder_path` failed `os.path.isdir`, with no protection against an NFS reconnect, Unraid share-reload, or USB disconnect briefly making every path look unreachable. A new `_watched_roots_reachable()` probe `os.stat`s every enabled watched folder before either cleanup runs and aborts the entire pass on the first OSError. An empty watched-folder list also short-circuits the cleanup so an empty config can never wipe rows.
- **Orphan `wanted_items` after stale-series cleanup (audit S1-5)** — `_cleanup_stale_series` called `delete_standalone_series(sid)` directly, which removes the series row but leaves any `wanted_items.standalone_series_id` pointing at a non-existent series. The cleanup now goes through `services.standalone_manager.delete_series_cascade`, which deletes the dependent wanted_items in the same transaction.
- **Watcher overwrote NFO-sourced metadata (audit S1-2)** — When a new episode was dropped into a series folder, the watcher's `process_single_file` jumped straight to `MetadataResolver.resolve_series` without ever calling `parse_series_nfo`. With a TVDB ID present in `tvshow.nfo` the upsert overwrote it with whatever the resolver returned (often `None` during transient TMDB outages), so the same series flapped between `metadata_source="nfo"` after a full scan and `metadata_source="filename"` after a single watcher event. The watcher now mirrors the full-scan NFO-first flow exactly.
- **Resolver cache was completely dead code (audit S1-1)** — `metadata.MetadataResolver._get_cached` / `_set_cached` accessed `db.standalone` as if it were an attribute on the SQLAlchemy session (`hasattr(db, "standalone")` always evaluated `False`), and additionally called `cache_metadata(cache_key, data)` with the wrong arity (the actual signature requires `(cache_key, provider, response_json, ttl_days)`). Every standalone scan re-hit TMDB / TVDB / AniList because the `metadata_cache` table was never written or read. Both helpers now import the standalone cache functions directly and serialise to JSON.
- **Filename-stub results poisoned the cache (audit S1-6)** — Once the cache layer was repaired, transient TMDB outages would have written a filename-only stub (`metadata_source="filename"`, every ID `None`) into `metadata_cache` for the full 30-day TTL, so even after the upstream came back online the resolver would return the stub for a month. The cache write now skips any result whose `metadata_source == "filename"`.
- **`_scan_lock` was process-wide ineffective (audit S1-3)** — `launch_full_scan`, `launch_folder_scan`, `scan_series_or_fallback`, and the scheduled `standalone_scan_tick` each instantiated a fresh `StandaloneScanner()`, so the per-instance `_scan_lock` only protected against re-entry on the same object — parallel scans simply created independent scanners with independent locks. A new `get_scanner()` module-level singleton with double-checked locking funnels every entry point through the same instance and therefore the same lock.
- **`upsert_standalone_series` / `upsert_standalone_movie` raced on UNIQUE constraint (audit S1-4)** — The repository performed SELECT-then-INSERT against `folder_path` / `file_path`, both of which carry `UNIQUE`. A full-scan and a watcher event landing on the same folder simultaneously could pass the SELECT in parallel and race at INSERT, raising IntegrityError up to the route layer. Both upserts now catch IntegrityError, roll back, re-fetch the row, and apply the UPDATE — race-safe across SQLite and Postgres without dialect-specific ON CONFLICT.
- **TMDBClient surrendered immediately on 429 / transient 5xx (audit G2)** — Any rate-limit or 502/503/504 from TMDB collapsed straight through the resolver to the filename-stub fallback, persisting bad metadata for that scan. `_get` now retries once, honouring TMDB's `Retry-After` header up to a 10-second cap (with a 1-second default for missing/invalid headers) and falling back to a 1-second wait for transient 5xx. Persistent failures still return `None` so the resolver chain can proceed to TVDB / AniList.
- **`/refresh-metadata` blocked Flask workers (audit G4)** — The route called `refresh_series_metadata_sync` synchronously, so a slow TMDB lookup tied up a Flask worker thread for the duration. The route now schedules `refresh_series_metadata_async` and returns `202 Accepted` immediately; the UI picks up the refreshed data on the next series-detail fetch.

### Added
- **Symlink-cycle detection in `os.walk` (audit S0-3)** — Scanner walks now track every directory by its `(st_dev, st_ino)` tuple and prune subdirectories whose inode has already been visited. A circular symlink (`/media/x → /media/`) used to walk forever with `followlinks=True`; it now short-circuits at first repeat and logs a warning.
- **Bounded watcher stability-check pool (audit G3)** — `MediaFileWatcher` previously ran the 2-second file-stability sleep inline in each `KeyedDebouncedCallback` Timer thread, so a bulk import of 100 files spawned 100 concurrently sleeping threads that then stormed the DB and external APIs. Stability checks now flow through a shared `ThreadPoolExecutor(max_workers=4)` so the watcher stays responsive without flooding downstream services.

### Tests
- **+24 new regression tests** (`tests/test_standalone_audit_2026_05_09.py`) covering each of the twelve findings above, plus rewrites of `tests/test_metadata.py::TestCache`, `tests/test_routes_standalone.py::TestRefreshMetadata`, `tests/test_standalone_manager.py`, `tests/test_standalone_manager_ext.py`, and `tests/test_standalone_scanner.py::TestCleanupStale*` to match the new contracts. Full standalone + metadata + nfo sweep: 508 passed, 1 skipped (POSIX-only symlink-cycle test).

## [0.92.1-beta] - 2026-05-08

### Fixed
- **`/providers/health` exposes new metrics** — Follow-up to 0.92.0-beta: the dashboard-oriented `/providers/health` endpoint now mirrors the new `successful_searches`, `download_rate`, and `result_rate` fields from `/providers`, so any client consuming the health overview gets the same data shape as the full provider list. Without this, `download_rate` / `result_rate` rendered as `null` on this endpoint while showing correct values on `/providers`.

## [0.92.0-beta] - 2026-05-08

### Added
- **Provider result-rate metric (audit C1)** — Provider tiles + the editor drawer now show two stacked bars: the new **Treffer-Quote** (`result_rate` = providers that returned ≥1 hit / total searches, accent-coloured) above the existing **Download-Quote** (`download_rate` = sub actually downloaded from this provider / total searches, traffic-light coloured). The two metrics together make it obvious whether a provider with thousands of searches and 0 % downloads is dead (no hits at all) or merely outranked by a stronger competitor. New SQLAlchemy column `provider_stats.successful_searches` is incremented by `record_search(success=True)`; the API exposes the new fields as `successful_searches`, `result_rate`, and `download_rate`. The legacy `success_rate` field is kept as an explicit alias of `download_rate` so older clients continue to work.

### Fixed
- **Stale `auto_disabled` in `/providers/health` (audit B1)** — `manager_status_mixin.get_provider_status` previously sourced from `get_provider_stats()`, which returned the raw DB row and so kept a provider flagged as `auto_disabled=True` indefinitely once its `disabled_until` had passed (the actual search path called the cooldown-aware `is_provider_auto_disabled()` and re-enabled the provider transparently — but the UI never noticed). The status mixin now sources from the cooldown-aware `get_all_provider_stats_enriched()` mirror, so a provider whose cooldown has expired shows up immediately as healthy without waiting for the next search to write through. Concretely fixes the live `jimaku` row that had been showing `disabled_until=2026-04-15` 24 days into the past.
- **`/tools/convert` UTF-8 decode failure on legacy SRTs (audit B2)** — `pysubs2.load(path)` defaults to UTF-8 and raised `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xa3 in position 4` for any CP1252 / Latin-1 / MacRoman SRT. The endpoint now mirrors the `chardet` detection pattern already in use by `/tools/content`, `/tools/analysis`, and `/tools/common-fixes`, then passes the detected encoding to `pysubs2.load(path, encoding=…)` and falls back to a lenient `latin-1` decode if pysubs2 still raises. Conversion now succeeds on every legacy encoding without the user having to pre-transcode the file.

### Tests
- **+9 audit regression tests** (`tests/test_audit_2026_05_08.py`) — three for the cooldown-mirror (expired clears, active stays, status mixin agrees with the enriched view), three for the new `successful_searches` / `result_rate` / `download_rate` shape, three for the convert encoding path (default UTF-8 fails, explicit CP1252 succeeds, latin-1 fallback never raises). Refresh of `tests/test_providers_init_refactor_safety.py::_STATS_KEYS` to pin the new keys (`successful_searches`, `download_rate`, `result_rate`) into the public-API contract.

## [0.91.0-beta] - 2026-05-08

### Security
- **Prompt-injection guard hardening (P3)** — Added `translation/prompt_safety.py` as the central choke point for every untrusted field that flows into an LLM prompt: subtitle lines, glossary terms, `series_context`, `lookback`/`lookahead`. The default `LLMBackend._assemble_messages` now funnels every untrusted field through `escape_for_prompt`, so Claude / OpenAI / ChatGPT / Gemini / Mistral / DeepSeek backends share the same Trojan-Source / zero-width / line-separator / Unicode-Tag-block / soft-hyphen / invisible-operator defences that previously fired only on the Ollama trained-prompt path. New batch-geometry cap (`MAX_BATCH_LINES=100`, `MAX_BATCH_CHARS_TOTAL=50000`) rejects 100k-line / 10 MB-line attacks before any API cost is incurred. Ollama's `series_context` is now escaped *before* the `{series_context}` format substitution so the placeholder cannot be used to re-introduce raw newlines.
- **Provider filename sanitisation at API boundary (P2)** — Provider-supplied `result.filename` values now run through `werkzeug.secure_filename` once at the JSON-response boundary in `wanted_search/search.py::_safe_provider_filename`, instead of patching each of the 19 provider adapters. Closes the coverage gap where 15 of 19 adapters never sanitised the upstream value before exposing it via the API.
- **SSRF bypass class fixed in `validate_service_url` (R4-01)** — Internal pentest against 0.90.0-beta found a wide bypass surface for `PUT /api/v1/config` URL fields (`sonarr_url`, `radarr_url`, `ollama_url`, etc.): loopback literals (`127.0.0.1`, `[::1]`, `127.0.0.0/8`), decimal IPv4 (`2130706433` = 127.0.0.1, `2852039166` = AWS / Azure / GCP metadata), octal / hex IPv4 (`0177.0.0.1`, `0x7f.0.0.1`), IPv4-mapped IPv6 (`[::ffff:127.0.0.1]`), the unspecified address (`0.0.0.0` / `0`), the Docker bridge (`172.17.0.1`), and DNS hostnames such as `localhost` that the original validator never resolved. New `_normalise_to_ip` (handles non-canonical encodings via `socket.inet_aton` + IPv4-mapped IPv6 unwrap) plus `_check_ip_address` (rejects `is_unspecified`, `is_loopback`, `is_link_local`, and any address inside the metadata networks) cover every form; DNS hostnames are resolved via `socket.getaddrinfo` and every answer re-checked. Private LAN (10/8, 172.16/12, 192.168/16) deliberately stays allowed for homelab Sonarr / Radarr / Ollama. DNS rebinding (validate-time vs fetch-time mismatch) is documented as a known deferred limitation.
- **XXE / Billion-Laughs defence in XML parsers (R4-02)** — `anidb_mapper`, `anidb_sync`, `providers/podnapisi`, and `standalone/nfo_parser` switched from stdlib `xml.etree.ElementTree` to `defusedxml`, so a compromised AniDB / anime-list / Podnapisi feed (or a malicious `.nfo` planted alongside subtitle downloads) cannot pivot into XXE / Billion-Laughs / DTD-based attacks. Podnapisi keeps its `lxml` fast-path via `defusedxml.lxml.fromstring`, with the stdlib fallback also defused.

### Tests
- **+73 security tests** across `tests/test_security_prompt.py` (+51 cases for the prompt-safety module + extended Unicode codepoint coverage + glossary hardening), `tests/test_security_download.py` (+6 cases for the API-boundary filename sanitiser), and the new `tests/test_security.py` (+22 cases for the SSRF bypass forms and XXE / Billion-Laughs payloads). Full security suite green (103 / 103 in the prompt + download + general security trio; 549 / 549 across the broader translation + wanted-search + security regression sweep).

## [0.90.0-beta] - 2026-05-07

### Added
- **Disk safety-valve for wanted_search** — When the `/config` device crosses the configured threshold (default 98 %), `wanted_search` now early-returns with `paused_reason="disk_critical"` instead of fetching the eligibility list, querying providers, or writing downloads. Configurable via the new UI setting `wanted_search_disk_pause_pct` (range 50.0–100.0; set to 100.0 to disable). Closes a V1 readiness gap surfaced by the 2026-05-07 audit: with the prod host at 97 % usage, a single bulk run could push `/config` over the cliff and corrupt the application DB.
- **Auto-mark-as-unsourceable** — A wanted item that fails through the configured number of slow-mode cycles (default `wanted_search_max_slow_cycles=3` — i.e. once `search_count` reaches `max_attempts + max_slow_cycles`) now moves to `status='unsourceable'` and drops out of the scheduler queue, instead of cycling indefinitely every 30 days. Existing slow-mode items escalate organically as they hit the threshold. New UI setting `wanted_search_max_slow_cycles` (range 0–999; set to 0 to skip slow-mode entirely, set high for legacy never-escalate behaviour). Eliminates the "2084 wanted, never shrinks" UX wart for items where the target language genuinely is not available at any provider.

## [0.89.0-beta] - 2026-05-06

### Added
- **Localized provider editor + add modal** — Provider editor and the new "Add Provider" modal are fully translated in DE/EN.

### Fixed
- **Legacy_frozen regression in wanted-search** — Items hitting `wanted_max_search_attempts` while `wanted_auto_translate` was disabled were left with `failure_kind=NULL` and `retry_after=NULL`, which caused `_filter_eligible` to drop them forever. The "no result" exit now funnels through `record_search_outcome` so the slow-mode contract is honoured (1 retry per ~30 days). Migration `a7f2e1c9d3b4` reapplies the 2026-04-27 resurrection UPDATE to the ~2005 rows that already slipped through.

### Changed
- **Translation backend recommendations** — Dropped a broken model preset; the UI now suggests `qwen2.5:14b` / `llama3.1:8b` / cloud backends as general-purpose Ollama options that reliably produce DE output.

## [0.88.0-beta] - 2026-05-04

### Changed
- **UI-first configuration convention (semi-breaking for `.env` users)** — `Settings` is now a composite of `BootSettings` (a `pydantic_settings.BaseSettings` with exactly 11 fields: `port`, `api_key`, `media_path`, `config_dir`, `db_path`, `database_url`, `redis_url`, `log_level`, `log_file`, `log_format`, `cors_origins`) and `UISettings` (a plain `pydantic.BaseModel` with all 200+ other fields). `BaseModel` cannot load environment variables by language design, so every legacy `SUBLARR_<ui_field>` env var is now silently dropped at startup. `reload_settings(overrides=...)` writes only to UI fields; boot fields stay env-only. The composite class keeps full backwards-compat across ~370 existing call sites via a `__getattr__` forwarder, so `settings.target_language`, `settings.opensubtitles_api_key`, `settings.get_safe_config()` etc. all still work unchanged. See the [Upgrade Guide → 0.88.0-beta](https://sublarr.de/docs/getting-started/upgrade-guide/) for the migration map (legacy env-var group → new Settings UI page).

### Added
- **Loud per-key startup warnings for ignored env vars** — `create_app()` calls `warn_on_ignored_env_vars()` after settings + logging are wired. Every `SUBLARR_<ui_field>` found in `os.environ` produces a discoverable `WARNING config_settings: Ignoring SUBLARR_X — UI field, not env-loadable since v0.88.0-beta. Move to Settings UI.` line. Boot-field env vars (the 11 above) stay silent; unrelated env vars without the `SUBLARR_` prefix are ignored. Two regression tests assert the per-field log line and the ignored-list return value.
- **CI linter enforcing the UI-first contract (`tools/lint_no_new_env_fields.py`)** — AST walker over `backend/config_settings.py` that asserts: (1) `_ALLOWED_BOOT_FIELDS` frozenset is the source of truth; (2) `BootSettings` declares exactly those fields — no more, no less; (3) `UISettings` does NOT subclass `BaseSettings` (otherwise env loading would silently come back); (4) no other class in the file subclasses `BaseSettings`. Self-test in `tools/test_lint_no_new_env_fields.py` exercises 6 cases (1 happy + 5 violation paths). Wired into CI between the existing `is_safe_path` linter and mypy. Refuses any future PR that tries to add a new env-loadable field outside the curated 11-entry allowlist.

## [0.87.1-beta] - 2026-05-04

### Security
- **Subtitle-track extraction path traversal (Tier-0)** — `/library/series/<id>/extract-tracks` and `/series/<id>/batch-extract-tracks` baked the user-supplied `language` body field straight into the sidecar output path. A value like `"../../etc/cron.d/evil"` could write extracted subtitle bytes to an arbitrary filesystem location. Added ISO-639 language-tag validation plus a post-resolution check that the output directory matches the source video directory. Same hole closed in the batch path where the language tag arrives via container metadata (also attacker-controlled).
- **Config update wiped real secrets (Tier-0)** — `PUT /config` masked password roundtrips at the top-level scalar level, but JSON instance blobs (`sonarr_instances_json`, `radarr_instances_json`, mediaservers, …) embed `***configured***` as *subkey* values. A naive PUT-after-GET overwrote the real `api_key` with the literal mask string. Now deep-merges masked subkeys with the stored value before persistence; `test_path_mapping` is constrained to `media_path` via `is_safe_path`.
- **Trash-restore manifest poisoning (Tier-0)** — `POST /subtitles/trash/restore` read `trashed`/`original` paths from `manifest.json` (which lives inside `media_path`, often a user-writable share) and `shutil.move()`'d them with no boundary check. A poisoned manifest could move arbitrary system files. Both ends of every move now pass `is_safe_path` against `trash_root` and `media_path` respectively.
- **Hook executions silently dropped (Tier-0)** — `_execute_and_log` ran in a `ThreadPoolExecutor` worker without a Flask app context. Every DB call and the `hook_executed` signal handler raised `RuntimeError`, which the catch-all swallowed — every hook execution looked successful but logged nothing. Now wraps the whole body in `app.app_context()`.
- **Webhook-secret roundtrip mask leak** — `PUT /hooks/webhooks/<id>` accepted a client-echoed `***configured***` as the new HMAC `secret`, overwriting the real signing key with the literal mask string on every GET-edit-PUT cycle. Now drops `secret` from the payload when the client sends back the sentinel.

### Added
- **`is_safe_path` arg-order linter** — `tools/lint_is_safe_path.py` walks every Python file in `backend/` and flags any `is_safe_path(base, candidate)` call with the arguments reversed. The reversed-args bug class has surfaced twice in the past (`routes/cleanup.py` audit + `routes/remux.py` commit `b03e305b`). Self-test in `tools/test_lint_is_safe_path.py` exercises 1 good file + 3 reversed patterns; CI step added between ruff format and mypy. Current scan: 0 findings.

### Changed
- **Rate limits + clamps on amplification routes (Tier-1)** — added `@limiter.limit(...)` to all heavy ffmpeg/Tesseract endpoints and bounded parameter ranges so a single request can't trigger multi-GB allocations: `audio.py` (5 endpoints, width [100, 8000], sample_rate [10, 1000]), `video.py` (4 endpoints, screenshot width [160, 3840], path-separator check on bare segment names), `ocr.py` (3 endpoints, Tesseract language regex `^[a-z]{3}(\+[a-z]{3})*$`, 256-entry LRU cap on `_ocr_jobs`), `nfo.py` (single + series), `spell.py` (locale-tag regex, 10000-entry custom-words cap).
- **Webhook + scoring + log limits** — `retry_count` clamped to `[0..10]`, `timeout_seconds` to `[1..300]`, `hooks/logs.py` `?limit` capped at 1000, `hooks/scoring.py` provider name ≤ 64 chars and modifier clamped `[-100, 100]`, `subtitle_processor.py` `older_than_days` non-negative-int guard.
- **Config import SSRF guard** — `POST /config/import` now validates URL fields through the same `_url_fields` set as `update_config`, plus a list-payload guard.
- **Onboarding refire guard** — `/config/onboarding/complete` refuses to re-fire when already marked complete.

### Tests
- Refreshed two stale tests after upstream refactors: `test_process_undo_409_on_os_error` now patches `os.replace` (the new atomic-swap call after commit `3ce75d8c`) instead of the long-gone `shutil.move`; `test_accepts_audio_track_index` and `test_missing_index_defaults_to_none` now monkeypatch `_is_whisper_enabled` to true (gate added in `d4aa25ca`, tests never updated).

## [0.87.0-beta] - 2026-05-03

### Added
- **Inline cue-text editing in the Waveform tab** — promised in 0.85.0 as a "subsequent step". Double-click the text cell of a row in the synchronized cue list (only when the editor is unlocked) to open an inline textarea; Enter commits, Shift+Enter inserts a newline, Esc cancels, blur commits. Each commit pushes the pre-edit content onto the same waveform undo stack used by timing edits, so the toolbar Undo/Redo/Save buttons work uniformly across both edit kinds. ASS cues that contain override tags (`{\b1}`, positioning, fades, etc.) are refused with an info toast pointing the user to the source-tab — silently overwriting them would destroy styling the user can't see in the cue-list view.

### Fixed
- **Waveform: undo back to disk-state now clears the dirty flag** — `hasUnsavedChanges` was a flag that only flipped one way (set to `true` on every edit, `false` only on save). Undoing every edit back to the originally-loaded content left "Unsaved" pinned and the Save button enabled even though the in-memory content matched what was on disk. Replaced the flag with a derived `content !== baselineContent` comparison; `baselineContent` updates on initial load and after every successful save (both waveform-Save and CodeMirror-Save paths), so the UI now reflects the true dirty state.
- **Waveform: requestAnimationFrame leak on modal close** — the visible-range recompute effect scheduled a `requestAnimationFrame` callback on every native scroll / resize / zoom event, but the cleanup path didn't `cancelAnimationFrame`. If the user closed the modal while a recompute was in flight, the queued callback would call `ws.getDuration()` on an already-destroyed WaveSurfer instance. Added a `cancelled` flag plus a `wsRef.current === ws` identity check inside the callback, and `cancelAnimationFrame` in the cleanup so the queue is drained before WaveSurfer gets destroyed.
- **Waveform: Save button no longer triggers whole-tree re-renders during save** — `handleWaveformSave` had the entire React Query mutation object in its `useCallback` dep array. Every `isPending` tick from React Query re-created the callback identity, which propagated through `WaveformEditor` and forced its sub-tree to re-render on every state change of the in-flight save. Destructured to `{ mutate, isPending }` so the callback identity stays stable across the save flight.

### Changed
- **Waveform: removed the dead WaveSurfer `scroll` event listener** — the comment already said WaveSurfer v7's `scroll` event is unreliable (doesn't fire on programmatic `ws.zoom()`), and the visible-range recompute is owned entirely by the native scroller listener + `ResizeObserver`. The `ws.on('scroll', ...)` subscription was just dead weight; removed.
- **Toast call-site cleanup** — three `toast.warning(...)` / `toast.error(...)` calls in the modal would have thrown a runtime `TypeError: toast.warning is not a function` because the toast helper is a single function with a `(message, type)` signature, not an object with named methods. Replaced with the supported `toast(msg, 'info'|'error')` form.

## [0.86.6-beta] - 2026-05-03

### Fixed
- **Waveform sync-scroll: borderLeftColor via inline-style** — Tailwind v4 kept overriding the left-border colour through the `border-border` shorthand on this row, regardless of whether we used `border-l-{token}`, `border-l-[#hex]`, or `[border-left-color:#hex]` arbitrary-property syntax. The class string carried the right utility, but the computed style stayed at the gray `--border` token. Worked around with an inline `style={{ borderLeftColor }}` — CSS specificity rules guarantee inline-style beats any class selector, so the cyan/amber stripes now actually render. Permitted by the project's "Tailwind-can't-reach" inline-style escape hatch.

## [0.86.5-beta] - 2026-05-03

### Fixed
- **Waveform sync-scroll: arbitrary-property border-left-color** — 0.86.4's `border-l-[#hex]` arbitrary VALUE syntax also failed to override `border-border`'s shorthand color in Tailwind v4 (computed `borderLeftColor` stayed at the gray `--border` token even though the class string carried the hex). Switched to arbitrary PROPERTY syntax `[border-left-color:#hex]` which emits the CSS rule directly and is no longer subject to shorthand overrides. The colored left stripes (cyan for in-viewport / active, amber for now-playing) should now render reliably.

## [0.86.4-beta] - 2026-05-03

### Fixed
- **Waveform sync-scroll: visible left-border stripe** — 0.86.3's `border-l-[var(--accent-dim)]` arbitrary value didn't resolve through Tailwind v4 (computed border stayed at the default gray `--border` token), so the left-stripe distinction between in-viewport and out-of-viewport rows was missing. Switched to hex literals (`#0a7089` for in-viewport stripe, `#1DB8D4` for active selection, `#f59e0b` for now-playing) so the borders are guaranteed to render. The cyan-tinted background already landed correctly in 0.86.3.

## [0.86.3-beta] - 2026-05-03

### Changed
- **Waveform sync-scroll: cyan-tinted band + active-row ring** — 0.86.2's `bg-elevated` switch made the in-viewport rows technically distinguishable, but the ~14-RGB-unit difference vs the dark cue-list container was still too subtle to read at a glance against the spectrogram-lit modal. Replaced with explicit cyan-tinted backgrounds via Tailwind v4 arbitrary values (`bg-[rgba(29,184,212,0.06)]` for in-viewport, hover `0.14`) plus a `border-l-[var(--accent-dim)]` stripe — guaranteed-visible regardless of any token-resolution edge cases. Active selection also gains a `ring-2 ring-inset ring-[var(--accent)]` so the bright cyan now-selected cue is unambiguous. Now-playing keeps its amber band.

## [0.86.2-beta] - 2026-05-03

### Changed
- **Waveform sync-scroll: visible tint + list-follows-wave + playhead highlight** — 0.86.0–.1's "subtle" `bg-surface/60` tint was effectively invisible against the dark `bg-primary` cue list, so editors couldn't see the in-viewport flag the wave was actually computing for them. Three concrete upgrades:
  - **Visible in-viewport tint.** Switched from `bg-surface/60` to `bg-elevated` plus a 4 px `border-l-accent-dim` stripe — the rows currently visible on the wave now form a clear band in the list. Active selection keeps its bright `border-l-accent` so it stays the unambiguous focus.
  - **Auto-follow when the wave scrolls.** When the wave's visible window changes (zoom, manual scroll, programmatic seek), the list auto-scrolls so the first in-viewport cue lands at the top of the list lane. Suppressed for ~3 seconds after any user wheel/pointerdown on the list itself, so reading ahead isn't yanked away whenever the wave moves.
  - **Now-playing highlight** while audio plays. New `playheadSec` state, exposed by `useWaveformRegions` via WaveSurfer's `timeupdate` event (throttled to 10 Hz so playback doesn't trigger 60 list re-renders per second). The cue containing the playhead picks up a warning-tinted `bg-warning-bg + border-l-warning` band — visually distinct from both the active selection and the in-viewport set, so editors can audit what they're hearing right now even when no cue is selected.

## [0.86.1-beta] - 2026-05-03

### Fixed
- **Sync-scroll highlight flagged ALL cues as "in viewport"** — 0.86.0's WaveSurfer `scroll`-event subscription only fires on user-initiated scrolls, not on programmatic `ws.zoom()` calls. The seed-on-ready fallback measured the wrapper width BEFORE the post-ready zoom had applied (when the wave still fits the full audio in the container width), so `visibleRange` degenerated to `[0, total_duration]` — every cue passed the intersection test, the entire list lit up as "visible", and the feature looked like a no-op. Replaced the seed with a real scroller-bound effect: native `scroll` event + `ResizeObserver` on both wrapper and scroller, recomputed after every zoom change inside a `requestAnimationFrame` so layout has flushed. Verified in prod with E01 of Witch Hat Atelier (285 cues, 23 min audio): `inViewportCount` now reflects the actual ~10–25 cues currently on screen instead of all 285.

## [0.86.0-beta] - 2026-05-03

### Added
- **Waveform editor — clean wave + lock-by-default + Undo/Redo/Save + full-height list + sync-scroll** — five interlocking refinements that turn the Stacked-Lanes layout from "draggable rectangles plus a list" into a real production-ready timing surface:
  - **Region labels removed from the wave.** With 285+ cues per episode, dimmed labels overlaid on tightly-packed regions still produced an unreadable wall of letters. Cue text now lives only in the list lane below the wave; regions are pure timing rectangles. The wave is for audio reading, the list is for text reading — separate surfaces, separate jobs.
  - **Locked by default.** The Waveform tab opens read-only — drag, resize, L/R click-set and S/D hotkeys are inert until the editor explicitly clicks the **Gesperrt → Entsperrt** toolbar toggle. Protects against the "I just wanted to scroll, I didn't want to retime cue 47" footgun. The unlock state visualises with a warning-tinted button so the editor can see at a glance whether they're in look-mode or touch-mode.
  - **Undo / Redo / Save buttons in the toolbar.** Each waveform-driven cue-timing edit now pushes the previous content onto a per-modal undo stack; Undo pops back, Redo reapplies. Clear-on-fresh-edit semantics, so the user can't fork timelines. Save POSTs the dirty content to `/tools/content` directly from the Waveform tab — no more tab-hop to CodeMirror to persist a region drag. Save button stays disabled while there are no unsaved changes and shows an inline spinner during the round-trip.
  - **Cue list fills the full remaining height.** The 5-row visible cap is gone; the list now grows with the modal via `flex-1 min-h-0`. Toolbar / active-cue card / wave keep their fixed heights at the top, the list lane absorbs everything below — typically ~25 rows visible on a 1080p screen vs 5 before.
  - **Sync-scroll highlight.** WaveSurfer's `scroll` event drives a `visibleRange: [startSec, endSec]` state that flows into the cue list. Rows whose `[start, end]` intersect the current wave viewport pick up a soft `bg-surface/60` tint and a faint left-border, so the editor can see at a glance which cues are visible on the wave right now without losing the active selection's accent highlight. Click on a row still seeks the wave to that cue's start (origin guard prevents the fight-the-user auto-scroll).

### Tests
- 1 `useWaveformRegions` test rewritten to assert no `content` is painted on regions; 1 modal-suite mock extended to cover `useSaveSubtitle`. Total frontend suite: 1023 tests, all green.

## [0.85.0-beta] - 2026-05-03

### Added
- **Waveform Stacked-Lanes layout** — restructures the Waveform tab from a "dashboard" layout (active-cue card above the wave + 12-control toolbar wedged below the wave) to a "control → focus → context" linear workflow. The toolbar now sits at the top (DAW convention; the editing zone — wave + list — stays together at the bottom for short mouse-travel), the active-cue card stays directly above the wave for "what am I timing right now" focus, and a new synchronized 5-row `WaveformCueList` lane appears underneath. Region labels overlaid on the wave dim from ~0.95 to ~0.55 alpha — the wave is no longer the primary text-reading surface, so labels remain only as faint navigation anchors during a drag. The new "Liste" toolbar toggle collapses the list when the editor wants the full ~250 px wave height back; preference persists in `localStorage` alongside the other waveform prefs. Cue list rows auto-scroll the active row into view on selection-change with an origin flag that suppresses the scroll when the user just clicked a row themselves — avoids the classic scroll-fight from bidirectional selection feedback loops. Read-only first pass; inline text editing, add/delete/split/merge UI affordances are layered in subsequent steps.

### Tests
- 11 new tests for `WaveformCueList` covering render / select / scroll / quality-dot semantics; 1 existing `useWaveformRegions` test updated to match the new dimmed-span content contract. Total waveform suite: 122 tests, all green.

## [0.84.1-beta] - 2026-05-03

### Fixed
- **Waveform audio blocked by CSP in production** — The Content-Security-Policy header had no `media-src` directive, so it fell back to `default-src 'self'` and blocked every `blob:` URL. WaveSurfer fetches the extracted audio from `/api/v1/tools/waveform-audio/`, wraps it in `URL.createObjectURL()`, and feeds the resulting blob into an internal `<audio>` element — which the browser charges against `media-src`, not `connect-src`. The Waveform tab in the subtitle editor was therefore unusable on prod; only the local Vite dev server, which emits no CSP, hid the bug. Added `media-src 'self' blob:` to the CSP. Verified locally with a same-origin blob: probe on `<audio>.src` — `loadstart` fires, console clean.

## [0.84.0-beta] - 2026-05-03

### Added
- **Waveform editor — Gold-Standard Edition** — seven UX upgrades that turn the Waveform tab from "draggable rectangles on audio" into a real Aegisub-class timing editor:
  - **Active-cue text bar** above the wave shows the currently selected cue's `Cue N / total`, start/end timecodes (`HH:MM:SS.mmm`), duration, and the cue text rendered multiline with ASS override tags stripped and `\N` converted to real newlines. When no cue is selected, hint copy invites the editor to pick one — no more tab-switching to know what you're aligning.
  - **Per-region text labels** — every region now carries a one-line label (truncated to 60 chars, override tags stripped, line breaks collapsed) drawn directly inside the region. Drag commits move the label with the region.
  - **Visible keyframe markers** — new toolbar pill ("Keyframes") paints thin teal vertical lines at every keyframe so the snap targets are no longer invisible. Default off because keyframes are dense (~one per 0.5 s); persisted in `localStorage`. Aside, the toolbar status now shows `Snap: N keyframes` when the toggle is on.
  - **Vertical amplitude zoom (1×–5×)** — toolbar slider drives WaveSurfer's `barHeight`, scaling the wave's visual amplitude so quiet dialogue (whispers, ambient narration) becomes editable without re-encoding. Persisted.
  - **Pitch-preserving playback rate (0.5×–2×)** — toolbar slider wired to `setPlaybackRate(rate, true)` (`preservesPitch=true`). Aegisub-style slow-mo audition for fast dialogue. Persisted.
  - **Gap/overlap quality markers** — pure helper `gapOverlap.detectGapsAndOverlaps()` scans adjacent cue pairs and paints red bars along the bottom for overlaps (`next.start < prev.end`) and amber bars for tight gaps (`< 80 ms`). Always-on by default; tooltips name the offending cue pair. On Archer S01E01 with 797 cues this surfaces 587 quality signals — exactly the kind of thing the editor wants flagged.
  - **Sticky time-axis ruler** — `TimelinePlugin` pinned above the canvas with primary labels every 5 s and secondary every 1 s. Stays in sync with horizontal zoom; removes the "where am I in the episode" friction during long zoom-in sessions.

### Tests
- 32 new unit tests across 4 new test files: `cueTextDisplay.test.ts` (16), `WaveformActiveCueBar.test.tsx` (7), `gapOverlap.test.ts` (8), `useWaveformRegions` (1 added for label propagation). 111 total in the waveform module — 0 regressions.

## [0.83.1-beta] - 2026-05-02

### Fixed
- **Waveform tab unreachable from SeriesDetail** — Three regressions blocked Plan B8's Waveform Editor end-to-end on the per-pill action menu, so 0.83.0's gold-standard timing surface was inaccessible in practice. Fixed in one commit:
  - `SeriesDetail.tsx` never threaded `videoPath` into `SubtitleEditorModal`, so the modal's `MODE_TABS` always suppressed the Waveform tab. `videoPath` now flows through `onPreviewSub` / `onEditSub` from `SeasonGroup`, carrying `ep.file_path` to the modal.
  - `ffmpeg` refused libopus at 22 050 Hz — Opus only accepts 8/12/16/24/48 kHz. Switched the waveform extract to 24 kHz so audio extraction stops failing on every real-world video. CI never caught this because tests mocked `subprocess.run`.
  - WaveSurfer.js issues its own internal fetch for the audio URL, bypassing our axios interceptor, so `/api/v1/tools/waveform-audio/` returned 401 forever. That single GET is now auth-exempt — the route already constrains lookups to a `.opus` file under `tempfile.gettempdir()` with high-entropy filenames, matching the existing OpenAPI / webhook exemptions.

## [0.83.0-beta] - 2026-05-02

### Added
- **Waveform editor — gold-standard subtitle timing surface** — the `Waveform` tab inside the subtitle editor modal is no longer a read-only viewer; it's now an Aegisub-class editing surface. Drag a region's left or right edge to retime a cue, drag the whole region to shift it (duration preserved), or use the new Aegisub L/R click-map to set the selected cue's start (left-click) and end (right-click) at the clicked time. Every drag-end and click commit snaps to the nearest video keyframe (within 150 ms) or neighbor cue boundary (within 80 ms), with ties broken in favor of the keyframe — the same convention Aegisub and SubtitleEdit use because keyframes are stronger anchors than nearby cue ends. A configurable minimum gap (default 80 ms) prevents accidentally collapsing a cue to zero duration. Snap targets come from new `GET /api/v1/audio/keyframes` and `GET /api/v1/audio/scenes` endpoints, both backed by the existing media-path security gate; PySceneDetect is an optional dependency, so installations without it just see no scene markers instead of an error.
- **Aegisub-style keyboard surface** — Space toggles play/pause; `S` and `D` set the selected cue's start and end at the playhead (snapped); `F` and `G` will split or merge cues once the parent modal exposes those callbacks; arrow keys nudge the playhead by 100 ms (1 s with Shift); Up/Down step the cue selection; `+` / `-` step zoom multiplicatively; `?` opens a help overlay listing every binding grouped by category. Bindings are scoped so typing in a text field never hijacks them, and the help overlay disables the global keymap while it's open so its own ESC dismisses it cleanly. EN + DE i18n keys ship under `editor.waveform.shortcut.*`.
- **Zoom + auto-center + audio-track picker** — toolbar slider (1–50 px/sec) drives `ws.zoom()` with the same multiplicative step the `+/-` keys use. An auto-center checkbox keeps the playhead centred during playback. When the underlying video has more than one audio track, a dropdown lets the user pick (e.g. JPN dialog vs. EN dub), and `POST /api/v1/tools/waveform-extract` now accepts an optional `track_index` to extract that specific audio stream. The backend cache key includes the track index so per-track extracts don't clobber each other; switching tracks back and forth is near-instant after the first extract per stream.
- **Spectrogram overlay (opt-in)** — pill button on the toolbar registers WaveSurfer's spectrogram plugin lazily so users who never toggle it on don't pay the FFT cost. Defaults match the plan's performance budget (`fftSamples=512`, Mel scale, 80 px tall) — cheap enough for live editing, plenty of detail for picking syllables out of dialogue. Preference persists in `localStorage`.
- **Audio scrubbing while dragging (opt-in)** — when enabled, dragging a region edge plays a 200 ms window around the moving boundary so the user can hear what they're aligning to without releasing the mouse. Throttled internally to ~30 Hz so a long drag doesn't become a zipper noise. Direction-aware: end-edge drags play `[end - 0.2, end]`; start- and whole-region drags play around `start`. Off by default (it's loud during long drags), preference in `localStorage`.
- **Scene-detection markers + snap-to-scene** — when PySceneDetect is installed, scene-cut boundaries paint as thin amber vertical lines on the waveform, anchored to percentage-of-duration so they stay aligned across zoom. Scene cuts also now act as a third snap pool (default tolerance 200 ms): drag-end and click commits compare keyframes, scenes, and neighbour cues by absolute distance and pick the closest hit, with ties broken in priority order keyframe > scene > neighbour. Hard cuts thus become explicit "stop here" anchors without ever overriding a tighter keyframe match.
- **ASS karaoke syllable overlay** — when the active cue is an ASS karaoke line (`\k`, `\K`, `\kf`, `\ko` overrides), the waveform paints a thin purple tick per syllable on top of the audio. New backend module `services/ass_karaoke.py` parses the syllable timings out of `event.text` (override-tags intact) and `routes/tools/parse` attaches them to ASS cues. Display only — Sublarr deliberately does not retime karaoke; that workflow stays in Aegisub. Eight backend parser tests + seven frontend overlay tests cover every variant including pre-tag content drops, zero-duration syllables, and tags interleaved with `\b1`-style override blocks.
- **Cue write-back from the waveform** — every drag-end, click-set, and S/D hotkey commits flows through `applyCueTiming(content, format, idx, start, end)`, a pure helper that rewrites a single cue's timing inside the SRT or ASS text body without re-stringifying the rest of the file. Multi-line text bodies, ASS Dialogue commas inside the Text field, CRLF vs LF endings, and SSA aliases are all preserved. VTT and unknown formats throw `UnsupportedFormatError`, which the modal surfaces as a polite toast and falls back to read-only behaviour. Drag commits land in the existing modal `content` state and respect the existing Save flow; CodeMirror-undo integration of waveform commits is documented as a follow-up since it requires sharing the edit history across two child components.

### Backend
- New `services/scene_detector.py` lazily imports PySceneDetect and exposes `detect_scenes(video_path, threshold=27.0)`. New `services/audio_visualizer.list_audio_tracks(video_path)` and `list_keyframes(video_path)` wrap `ass_utils.get_media_streams` and a fresh `_run_ffprobe_keyframes` boundary for testability. `requirements.txt` adds `scenedetect>=0.6.6,<1.0` (BSD-3-Clause); the import is lazy + optional so a stripped install just degrades the markers feature.
- `POST /api/v1/tools/waveform-extract` accepts an optional non-negative integer `track_index` and validates it at the boundary (rejects strings, bools, and negatives with HTTP 400). When present, ffmpeg is invoked with `-map 0:a:<idx>` and the audio cache key gains the track index dimension.

### Frontend
- New `components/editor/waveform/` module: `WaveformEditor.tsx` (replaces `WaveformTab` as the canonical editing surface; legacy import remains as a thin wrapper for one release), `useWaveformRegions.ts` (owns WaveSurfer + Regions + Spectrogram lifecycle, drag-end snap pipeline, L/R click-map, scrub-on-drag, zoom + auto-center + scene markers), `snap.ts` (pure snap helper), `applyCueTiming.ts` (pure cue-timing rewrite for SRT/ASS), `keymap.ts` + `WaveformHotkeys.tsx` + `WaveformShortcutHelp.tsx` (Aegisub keymap surface), and `WaveformAudioTrackPicker.tsx` (multi-track dropdown). The module ships 67 unit tests covering every snap branch, both click directions, drag-end edge detection, whole-region duration preservation, zoom + autoCenter + spectrogram + scrub gating, scene-marker positioning + cleanup, audio-track picker label/dispatch, hotkey dispatch + form-tag skip, help-overlay rendering + close behaviour, and SRT/ASS write-back including CRLF preservation and intra-text commas.
- `SubtitleEditorModal.tsx` switches its waveform tab from `WaveformTab` to `WaveformEditor` and wires `onCueChange` (writes through `applyCueTiming` into the modal's content buffer + marks unsaved), `selectedCueIdx`, and `onSelectAdjacentCue` so the keyboard Up/Down stepping has something to drive.

### Licenses
- All new dependencies are GPL-3.0-compatible: `scenedetect` (BSD-3-Clause). The frontend `wavesurfer.js@^7.12.5` Spectrogram plugin and Regions plugin ship with the existing package — no new JS dependency.

### Deferred
- **CodeMirror-undo integration of waveform commits** — drag commits enter the modal's content state but not the CodeMirror history, so Ctrl+Z inside the Edit tab won't roll back a waveform-driven retime. Will share the undo machinery in B9-era work.
- **E2E Playwright spec for the waveform editor** — relies on a fixture episode in CI; deferred to follow-up release.

## [0.82.4-beta] - 2026-05-02

### Fixed
- **Phantom subtitle tracks in Plex/Emby/Jellyfin** — Repair backups produced by the subtitle processor were written next to the active sub as `<base>.<lang>.bak.<ext>`. Media servers parse the segment immediately preceding `.srt` as a language code, and `bak` is the ISO-639-2/3 code for Bashkir, so every backup surfaced as a phantom "Bashkir (SRT)" track in the player UI. Backups now land in a hidden `<dir>/.sublarr/backups/` subdir media servers don't index. Pre-existing sibling-located backups remain readable via a fallback path resolver, so undo and bak-exists endpoints keep working until migration. Each successful restore opportunistically migrates the layout (one less file for the migration script). Adds `backend/scripts/migrate_subtitle_baks.py` for idempotent, dry-run-capable bulk migration.

## [0.82.3-beta] - 2026-05-01

### Changed
- **Settings page width and Health rail position** — the global content max-width was 1380 px which left wide monitors with large empty margins. Bumped to 1680 px so the list-detail-rail layouts have room to breathe. The `CollectionLayout` health rail moved from a 240-px sidebar column into a full-width strip beneath the list+detail row, and `HealthRail` itself now lays its cards out in a responsive 1/2/3/4-column grid (depending on viewport) instead of a single vertical stack. Net effect on `/settings/providers`: the detail pane gets the full available width, and the health items spread horizontally instead of piling up in a narrow column on the right.

## [0.82.2-beta] - 2026-05-01

### Fixed
- **Provider settings page health rail dominated by disabled providers** — `/settings/providers` rendered an "unhealthy" badge with a red X for every configured-but-disabled provider, so 18 off providers crowded out signals from the 9 active ones. The right rail now skips disabled providers entirely; only real conditions on active providers (rate-limited, circuit-open, unhealthy) appear there.
- **Provider detail pane duplicated the on/off state** — the toggle button already shows "Aktiviert" / "Deaktiviert", but the row directly below repeated the same state in a status pill. Hide that pill when the provider is plainly disabled with nothing else to report (no auto-disable, no test result, no error message), so the toggle is the single source of truth.
- **"Provider hinzufügen" button competed with the detail title** — the long button label squeezed into the narrow list-column header next to the detail's "Subf2m" title. Switched to an icon-only `+` button (24×24) with the original aria-label / title preserved for accessibility.

## [0.82.1-beta] - 2026-05-01

### Fixed
- **Upgrade scan respected `upgrade_enabled` only at the scheduler interval, not at runtime** — `services/scheduler.py` left the `upgrade_scan` job paused when `upgrade_enabled=False`, but `upgrade_scheduler._execute_scan()` itself never read the flag. A manual one-shot fire via `/api/v1/scheduler/upgrade_scan/run-now` (or any future code path that calls the tick directly) would still scan the library, find low-score downloads, and re-queue them — silently violating the user's explicit "no upgrades" preference. The scan now bails out at the top of `_execute_scan` with `{"queued": 0, "skipped": 0}` when the flag is `False`, so scheduled and ad-hoc invocations behave identically.

## [0.82.0-beta] - 2026-05-01

### Added
- **Anonymous OpenAPI discovery** — `GET /api/docs` (Swagger UI) and `GET /api/v1/openapi.json` are now exempt from the X-Api-Key gate, so power users can browse the full API surface without manually injecting a header. The Swagger UI still requires the key for "Try it out" calls via the standard Authorize flow, so authenticated endpoints remain protected.
- **Reusable Pydantic components** — `backend/schemas/api_components.py` introduces the first five domain models (`ErrorResponse`, `WantedItem`, `LanguageProfile`, `CleanupRule`, `SubtitleSidecar`) and registers each one in the OpenAPI spec under `#/components/schemas/<ClassName>` via `pydantic.model_json_schema()`. Routes can now reference shared shapes via `$ref` instead of inlining them, and the same models become the foundation for upcoming request-validation decorators and frontend codegen.

## [0.81.2-beta] - 2026-05-01

### Fixed
- **Single-item extract mislabeled stream language** — `POST /api/v1/wanted/<id>/extract` was reimplementing the legacy single-stream extractor inline and named the output sidecar after the wanted item's `target_language` (e.g. `de`) instead of the actual source stream's language. An English embedded stream landed at `*.de.ass` even though it contained English content. The route now delegates to the same `services.embedded_extractor` pipeline that the auto-extract drain and batch-probe use, so every text-based stream gets extracted and labelled by its own source language, off-target sidecars get trashed, and the response includes the same `extracted_count` / `sidecars_trashed` counters as the auto path. Legacy `stream_index` and `target_language` request fields are silently accepted for backward compat but no longer alter behaviour.

## [0.81.1-beta] - 2026-05-01

### Fixed
- **"API Key needed" on subtitle process/undo/restore actions** — Eight helpers in `api/system/tools.ts` (`processSubtitle`, `undoProcessSubtitle`, `checkBakExists`, `getInterjections`, `putInterjections`, `processSeries`, `processLibraryAll`, `updateSeriesProcessingConfig`) called bare `fetch()` against `/api/v1/...`, bypassing the axios request interceptor that injects the `X-Api-Key` header. With API-key auth enabled the per-pill HI removal / Common Fixes / Restore actions and the series/library batch-process buttons all returned 401 "API key required". All eight now route through the shared `api` axios instance, so the auth header is attached consistently.

## [0.81.0-beta] - 2026-05-01

### Changed
- **Clean episode/pill action split** — The per-episode `⋯` dropdown stopped duplicating sidecar-bound actions that the per-pill `⋯` already covered. Vorschau, Timing anpassen, Auto-Sync, Video-Sync and Health-Check now live exclusively on the language pill (no more `firstSubPath` heuristic that picked an arbitrary sub for the user). The episode menu keeps only genuinely episode-scoped actions: Vergleichen, Embedded Tracks, Interactive Search, History.
- **Pill timing opens the full sync modal** — The pill's "Timing anpassen" entry now opens the four-tab `SyncControls` modal (offset + speed + framerate + chapter) instead of the offset-only inline panel. Single timing entry point, full feature surface.

## [0.80.0-beta] - 2026-05-01

### Added
- **Subtitle backup management page** — Dedicated `/settings/cleanup/subtitle-backups` view, reachable from a footer link on the Cleanup settings page. Lists every `.bak.<ext>` file with language pill, modifier badges (HI/FORCED/SDH/CC), parent video, file size, age, and orphan status. Supports filtering (All / Orphans), per-row Restore (atomic swap-rename, never destructive) and Delete, plus bulk actions for purging orphans, purging aged backups (using `subtitle_bak_retention_days`) and a dry-run preview.
- **Compact per-pill action menu** — The dense per-language sidecar row in the series view is now `[Lang][Health][×][⋯]` (~8 controls instead of ~22). All static actions (Vorschau, Editor, Download, NFO exportieren, HI entfernen, Common Fixes, Timing, Restore) live in the per-pill `⋯` dropdown, so the row stays readable when an episode has many languages or modifier variants.

### Fixed
- **Atomic swap-rename for `/tools/process/undo`** — Restore previously did a destructive `move(bak → active)`, overwriting the post-process active sidecar with no way to redo. The endpoint now performs a 3-step atomic swap (`active → tmp`, `bak → active`, `tmp → bak`) using `os.replace`, with rollback on failure. The `.bak` file then holds the prior active state, so a second undo is a free re-undo with no data loss. When no active sidecar exists, falls back to a single rename.

### Changed
- **Removed redundant "Untertitel bearbeiten" from episode action row** — The legacy stand-alone Edit-link picked the first sidecar by deterministic order and duplicated the per-pill `Editor` action that now lives in every sidecar's `⋯` dropdown. Dropping the redundant link removes a confusing hot-spot from the episode header.

## [0.79.0-beta] - 2026-05-01

### Added
- **Subtitle backup (`.bak`) lifecycle** — Full management for the `.bak.srt`/`.bak.ass` files left behind by HI removal, common-fixes, and credit-removal in `subtitle_processor.apply_mods`. Backups no longer leak into the active sidecar list, a new `old_subtitle_baks` cleanup rule purges orphans (no parent video AND no active sub) immediately and TTL-aged backups after `subtitle_bak_retention_days` (default 30d). New `GET/POST /api/v1/library/subtitle-backups[/cleanup]` endpoints expose the same data to the UI.
- **Subtitle modifier badges** — Series and movie views now render small `HI`/`FORCED`/`SDH`/`CC` badges next to language sidecars so the user can see at a glance which variants exist for each track. The unmodified sidecar is always preferred as the "primary" entry.

### Changed
- **Single source-of-truth filename parser** — `subtitle_filename.py` replaces the per-call regexes that previously parsed sidecar names in `dedup_engine` and `scan_subtitle_sidecars`. The new suffix-stripper correctly handles nested modifiers like `ep.en.hi.bak.srt` (previously parsed as language="bak").

## [0.78.0-beta] - 2026-05-01

### Added
- **Auto-extract now keeps only wanted languages** — The scheduler-driven embedded-subtitle extraction (drained every ~2 min for items in the Wanted list) now extracts every text-based subtitle stream the container offers and trashes any sidecar whose language is not in the active profile's `target_languages` (plus `source_language` when auto-translation is enabled). Previously it only picked one "best" stream and never cleaned up non-target sidecars, so users with `wanted_auto_extract=true` saw the bare one-stream behaviour even though their profile said "keep de+en, trash the rest". The auto path and the UI Batch-Probe action now share a single `services.embedded_extractor` pipeline. Trash semantics are recoverable: both the container backup and trashed sidecars land under `remux_trash_dir` (`.sublarr/trash`), nothing is hard-deleted.

## [0.77.3-beta] - 2026-05-01

### Fixed
- **Path-traversal in `/api/v1/remux/backups/{restore,delete}`** — Both endpoints called `is_safe_path` with the arguments reversed, so the gate asked "is the trash dir inside the user-supplied path?" instead of the other way round. With `backup_path=/` (or any prefix of a trash dir) the check passed, then `os.replace("/", video_path)` would attempt to move the entire filesystem root. Switched all four sites to the standard `is_safe_path(candidate, base)` order, matching every other call in the codebase.
- **Symlink bypass in `/tools/video-sync` / `/tools/auto-sync` / `/tools/auto-sync/bulk`** — Manual `os.path.abspath().startswith(media_prefix)` checks did not resolve symlinks, so a symlinked file inside `media_path` that targeted `/etc/passwd` would pass the gate. All three endpoints now use `is_safe_path` (which calls `realpath`), and `auto-sync/bulk` additionally validates Sonarr-supplied paths so a compromised Sonarr can't advertise paths outside the configured library root.
- **Media-server PUT clobbered stored secrets** — `GET /mediaservers/instances` masks `api_key` / `token` / `password` as `***abcd`; the `PUT` endpoint used to write that masked string back as the new secret. The endpoint now detects the mask format and re-merges with the previously stored value so a UI round-trip no longer destroys credentials.
- **Media-server SSRF surface** — `url` field on both `/mediaservers/test` and `PUT /mediaservers/instances` now goes through `validate_service_url`, rejecting `file://`, `ftp://`, link-local IPs, and cloud-metadata IPs at the boundary.
- **Media-server arbitrary kwargs into server class** — `cls(**config)` accepted any JSON keys; `/mediaservers/test` now whitelists kwargs against the type's declared `config_fields[].key` set so callers cannot smuggle debug or admin attributes into the constructor.
- **Media-server limits** — 10/min Flask-Limiter cap on `/mediaservers/test`; cap of 32 instances per `PUT`.
- **`/api/v1/search?limit=abc` 500 → graceful fallback** — Route did `int(request.args.get("limit", 20))` without try/except; switched to `type=int` (silently coerces invalid input back to the default) and added a `max(1, ...)` floor so negative limits don't drift into SQLite "limit -5" territory.
- **`/search/rebuild-index` rate-limited** — Index rebuild walks every series/episode/subtitle row; now capped at 3/min in addition to authentication.

## [0.77.2-beta] - 2026-05-01

### Fixed
- **Notifications — filters + quiet hours actually applied** — Filter rules and quiet-hours blocks were read from settings but the gate functions returned the unfiltered result; both now short-circuit delivery as configured.
- **Backup — auto-backup settings wired into scheduler** — `backup_auto_enabled`, `backup_auto_interval_hours`, `backup_auto_retention_count`, `backup_auto_destination` were ignored by `start_backup_scheduler`; the scheduler now reads all four and runs the configured cadence.
- **Wanted scanner — no longer relaunches on every settings save** — Each save spawned an unscheduled daemon that bypassed slow-mode and backlog-reserve gating.
- **Whisper — four silent gaps** — Enabled toggle now honoured at the queue boundary; orphan jobs are DELETEd; the breaker no longer holds stale state across restarts; a `Semaphore(0)` deadlock on shutdown is gone.
- **Subtitle Tools — `/tools/convert` path-traversal gap** — Endpoint now goes through `is_safe_path` before touching the filesystem.
- **Cleanup — two path-traversal holes + 367 LOC orphan code dropped** — `/cleanup/non-target-subs` no longer accepts a body `media_path` override that bypasses the security gate.
- **Translation — `translation_enabled` flag now respected** — Six endpoints read the flag for responses but never gated submission; the flag is now enforced before queueing.
- **Marketplace — installed plugins actually load** — ZIP installs landed at `<name>/provider.py` but the loader only scanned the top level; loader now walks the package directory and DB sync mirrors uninstall.
- **Blacklist — Plan B3 hash dimension wired in** — The hash-blacklist code was implemented but unreachable; SHA-256 now computed and inserted on every successful download.
- **Integrations export — last secret-leak gaps closed** — JSON export keyword-only mask leaked Discord/Slack tokens, DB/Redis DSN, instance api_keys; mask now consults the canonical secret list.
- **Profiles + glossary + presets — four hardening fixes** — Cross-DB UNIQUE detection, TSV CSV-injection guard on import, type coercion on profile fields, bulk-import row cap.
- **API keys — three hardening fixes** — ZIP-bomb guard on `/import`, 400 instead of 500 on bad-shape config, CSV row cap.
- **System logs / support export — drifted secret mask** — DB DSN, Apprise URLs, `*_instances_json` were leaking through the support-export path; replaced with the canonical mask.
- **Authentication — `/auth/bootstrap` api_key leak** — With `ui_auth` disabled and `api_key` set, the endpoint returned the key. Bootstrap now returns the safe shape.
- **Onboarding — non-string profile crashes `/system/setup/complete`** — Non-dict / non-string payloads triggered an unhashable `TypeError` → 500; endpoint now returns a clean 400.
- **Health / diagnostics — auth-exempt endpoints rate-limited** — `/health` and `/update` were unauthenticated and uncapped; both now have rate caps and `/health` no longer leaks detail when `api_key` is unset.
- **Scoring — empty fansub group entries** — `"" in some_string` is True, so an empty preferred/excluded entry matched every release; entries are now filtered before comparison.
- **Activity / history — search events visible + indexed PK ordering** — `VALID_EVENT_TYPES` was missing `"search"` so `?type=search` returned 400 even though rows existed; `ORDER BY` now uses the indexed primary key `id DESC` instead of a dropped index.
- **Subtitle providers — `/providers/health` envelope mismatch** — Backend returned `{providers: [...]}` but frontend declared `Record<name, {circuit_state, rate_limited}>`; the StatusBar throttled warning and ProvidersCollectionView health rail were dead. Types and consumers now match the real backend shape.
- **Scheduler — manual run-now overlap silently dropped** — When a manual `/run-now` collided with a scheduled tick, the per-job lock returned without writing history, leaving "Run Now" toasts for executions that never happened. The collision now records a `skipped_overlap` row.
- **Dashboard / stats — `success_rate` + `downloads_today`** — StatusStripe's success-rate widget rendered "—" forever and the today widget rendered "+0" forever; the repo never set either field. `/stats` now returns both.
- **Library views — series-detail score lookups under SQLAlchemy 2.x** — Three subtitle/wanted lookups built `?`-placeholder queries with positional lists, which SQLAlchemy 2.x rejects on every backend; debug-level catch-alls hid the failure. Migrated to `text() + bindparam(expanding=True)` and promoted catches to WARN.
- **Audit follow-ups: rate-limits + pagination + scheduler init-pause** — `/providers/test/<provider>` and scheduler admin endpoints (run-now / pause / resume / PATCH / reset-default) get Flask-Limiter caps; pagination guards clamp `page>=1` and `per_page<=200` so `?page=0` no longer returns SQLite garbage / Postgres 500; `pause`/`resume` returns 503 `SchedulerInitialisingError` during the brief startup-paused window instead of a misleading 409.
- **Audit follow-ups: rerank throttle + budget refund + multi-key fallthrough** — `/rerank` defaults `force=false` so the 1h throttle is respected; `ProviderBudgetManager.refund()` accepts `key_id` and decrements the per-key counter; providers without a `rate_limits` ClassVar but with pool rows now consult `KeySelector.pick()` instead of falling through to singleton creds.
- **Audit follow-ups: `/library` mixed-mode + path-based extras filter** — Standalone fallback augments per-side instead of all-or-nothing, so Sonarr-managed series + standalone-scanned movies no longer drop the standalone half. Title-blacklist replaced with a path-segment heuristic — real movies titled "Sample" kept; sidecar files inside Sample/, Trailer/, Featurette/ folders filtered out.

### Tests
- +9 regression tests across the audit cycle: stats summary (`downloads_today` / `success_rate`), `/providers/health` envelope shape, scheduler `skipped_overlap` on overlap, subtitle-score expanding-bindparams query, mixed-mode standalone fallback, path-based extras filter (3 cases).

## [0.77.1-beta] - 2026-04-29

### Fixed
- **Orphan webhook settings page** — `WebhooksPage.tsx` was unreachable duplicate code; the same content already lived inline inside the rendered `SystemHooksPage`. Extracted that section into a shared `WebhooksSection` component, deleted the orphan, migrated its test.
- **Webhook pipeline died silently on uncaught exceptions** — The daemon thread spawned by `_spawn_pipeline` had no top-level error handling, so import errors / DB failures / SocketIO crashes silently killed the worker and the UI never learned the pipeline aborted. Added a wrapping try/except that logs the traceback and emits a new `webhook_failed` SocketIO event so the frontend can react.

### Changed
- **Per-route rate limit on incoming webhooks** — Sonarr / Radarr / Jellyfin webhook endpoints now enforce `30 requests/minute` per source IP. A misconfigured Sonarr hot-loop (or a leaked API key) would otherwise spawn unbounded daemon threads, each sleeping for the full `webhook_delay_minutes`. 30/min comfortably absorbs legitimate traffic on heavy libraries while killing pathological loops.

### Tests
- Webhook test that mocked `threading.Thread` globally now patches the spawn helper directly instead — the global `Thread` patch collided with `flask_limiter`'s use of `threading.Timer` for in-memory expiry.

## [0.77.0-beta] - 2026-04-29

### Added
- **Standalone Folder Manager in Connections** — Enable toggle, watched-folder list, add/edit/delete actions, and a per-folder scan trigger now live directly in Settings → Connections → Standalone-Modus. Previously the toggle and folder list lived in an orphan tab that was never rendered, leaving standalone mode unconfigurable through the UI.
- **Per-folder scan trigger** — A new `▶` button on each watched folder runs a one-off scan of just that folder via `POST /api/v1/standalone/folders/<id>/scan`, instead of forcing a full library sweep.

### Changed
- **Standalone scan interval is now scheduler-driven** — A new `standalone_scan` APScheduler job replaces the previous threading-based interval. Setting `standalone_scan_interval_hours = 0` pauses the job cleanly without leaking timers.
- **Live reload on folder/config changes** — Adding, editing, or deleting a watched folder reloads the StandaloneManager immediately; saving any `standalone_*` / `sonarr_*` / `radarr_*` setting reconfigures the watcher and reschedules the scan job in place. No server restart needed for either path.
- **Symlink paths are normalised on save** — POSTing or PATCHing a watched folder now stores the canonical `realpath`, so symlink/junction targets are recorded consistently regardless of which alias the user typed.
- **Better series root detection** — The scanner now uses common-parent detection instead of `os.path.dirname`, so season-foldered shows pin to the series directory rather than to a season subfolder.

### Fixed
- **`scan_series` actually rescans the series** — The manager-level fallback no longer hits a broken `hasattr` branch; both the API and the manager call the real `StandaloneScanner.scan_series` implementation.
- **`last_scan_at` is always stamped** — The timestamp now updates on both the empty-folder early-return and the end of a normal scan, so the UI reflects scan activity even when nothing changed.
- **Empty default-profile `target_languages` logged** — The scanner emits a warning instead of silently skipping language seeding when the default profile has no target languages configured.
- **`standalone_skip_extras` default mismatch** — The frontend toggle default is now aligned with the backend default (true), so first-load no longer shows the toggle as OFF before any save has happened.

### Tests
- +6 backend tests for the picklable scheduler tick, hot-reload of the StandaloneManager, and the `update_watched_folder_last_scan` repository wrapper.
- +3 backend tests for `realpath` normalisation, the new `scan_series` return shape, and folder hot-reload triggers on CRUD.
- +3 backend tests for the empty-profile warning and `last_scan_at` stamping on both empty and populated folders.
- Frontend `ConnectionsSettings.test.tsx` extended with `useApi` hook mocks for the folder manager.

### Internal
- CI release gate is now RC-aware (prevents accidental `:latest`/`:stable`/`X.Y.Z` publication when an RC build is in flight).
- **i18n cleanup (caught in RC UAT)** — `connections.standalone.desc_auto`/`desc_inactive` no longer point users to the now-deleted `Advanced → Library Sources` tab; they now refer to the folder manager rendered directly below the description.

## [0.76.9-beta] - 2026-04-28

### Fixed
- **`Sprachen & Profile` leaking into EN-mode Settings sidebar** — `SettingsNav.tsx` resolves `t('settings.nav.languages', 'Sprachen & Profile')` for the Subtitles → Languages & Profiles entry. The 0.76.4 i18n full-coverage pass added 19 of the 20 nav keys used by the component but missed this specific one, so EN users saw the German inline-default fallback between otherwise-translated siblings. Adds `settings.nav.languages` to both `en/common.json` ("Languages & Profiles") and `de/common.json` ("Sprachen & Profile"). Caught during post-deploy Playwright UAT against prod.

## [0.76.8-beta] - 2026-04-28

### Changed
- **Faster wanted-search ticks on large libraries** — Two N+1 query hot paths now use single batched queries: the per-series wanted-items lookup used by the min-attempts prefix in every wanted-search tick (`WantedRepository.get_wanted_by_series_bulk`), and the per-provider account-pool fetch behind `GET /api/v1/system/budget` (`ProviderAccountPoolRepository.get_enabled_grouped`). Both collapse from one-query-per-X to one-query-total; no behaviour change, just better scaling on large libraries and provider-pool counts.

### Fixed
- **Caplog test pollution from Alembic env.py** — `backend/db/migrations/env.py` now passes `disable_existing_loggers=False` to `fileConfig()`. Previously the default `True` silently disabled pytest's caplog handler for every test that ran alphabetically after a migration test, masking nine assertions in the full suite. Pure CI hygiene — no runtime impact.
- **Three V1 test-suite gaps** — Collapsed a nested `with` in `test_new_providers_batch2.py` (Ruff SIM117), added `PUT /api/v1/language-profiles/assign-bulk` to the route-safety guard, wrapped `SchedulerPage.test.tsx` in `QueryClientProvider`. Full backend suite now 4546 passed, 4 skipped, 0 failed.

### Docs
- **20 settings gaps closed in the Wiki** — `wiki_audit_settings.py` now reports 212/212 fields documented (was 192/212). Coverage added for the V1 budget manager, v0.71 embedded-SDH gating + foreign-track cleanup, Phase A4 translation context window, the Subtitle Automation queue, and wanted-search pacing. New `Settings → Scheduler & Automation` page in both EN and DE locales. Fixed `providers.md` prose typo: "16 native" → "22 native" (29 total stays correct).

## [0.76.7-beta] - 2026-04-27

### Fixed
- **Slow-mode bypass in wanted search filter** — Items that exhausted `wanted_max_search_attempts` should re-enter the search rotation roughly once every 30 days via the `no_result_slow` slow-mode contract that `record_search_outcome` already sets, but the eligibility filter `_filter_eligible` kept the hard `search_count < max` cap and silently dropped them. The filter now honours items at or above the cap when their `failure_kind == 'no_result_slow'` AND their `retry_after` window has elapsed; other failure kinds (provider_error etc.) still respect the cap. A new Alembic migration `f3d8e9c2a4b1` retroactively promotes legacy frozen items (search_count >= 3, failure_kind NULL, retry_after NULL) into the slow-mode contract, spreading the retry instants over the next 30 days via `id % 30` so the resurrected items don't all hit the providers in one tick. 2032 stuck items in production will rejoin the rotation. Eleven new tests pin the contract on both the legacy and adaptive paths.

## [0.76.6-beta] - 2026-04-26

### Changed
- **Profiles & Overrides UI rolled back.** The new dedicated Profiles & Overrides settings page has been removed in favor of the previous Language Profiles tab under Settings → Subtitles → Languages. The per-series and per-movie profile selectors as well as bulk profile assignment in the Library remain intact. The backend overrides API and database schema are kept untouched, so the feature can be revisited with a redesigned UI later without another migration.

## [0.76.5-beta] - 2026-04-26

### Fixed
- **i18n full-coverage pass.** A static audit caught 111 keys referenced by code but never defined in any locale file. 9 of them leaked raw keys to the UI in EN+DE (the FirstRun wizard's `language_step.*` and `automation_step.*` labels) and are now fully localized in `onboarding.json`. The other 102 fallback-pattern keys (English fallback that never translated to German) are now defined in en + de across `common`, `settings`, `library`, `statistics`, and `activity` namespaces — covers `common.{close, cancel, save, saving, loading}`, `status.scanning`, `cleanup_detail.*`, the entire `settings.X.Y` description / summary tree (providers / hooks / notifications.quietHours / system / translation / subtitles.fansubPreferences / automation.pipeline), `series_settings_panel.cleanup_*`, chart titles, and more. EN/DE parity verified at 100% across all 10 namespace files (2611 defined keys total).

## [0.76.4-beta] - 2026-04-26

### Fixed
- **Mojibake repair in en/de UI strings** — the Trash page expand/collapse arrows now show ▼ / ▲ instead of `â–¼` / `â–²`. Same root cause fixed for the horizontal-ellipsis (…), em-dash (—), right-arrow (→), and the math `≥` glyph in 7 strings per language.
- **Wanted page no longer leaks raw i18n keys** — the `wanted` and `wanted_extra` namespaces never existed in `activity.json`. 47 wanted.* keys + 3 wanted_extra.* keys added in en + de so column headers, status labels, action buttons, and the legend localize correctly.
- **Settings sidebar finally honours the language switcher** — 19 missing `settings.nav.*` keys plus `settings.categories.profiles.title` were falling through to inline German fallbacks. Defined the full set in en + de so labels like "App & Oberfläche", "Bereinigung", and "Untertitel-Automation" properly translate.
- **Activity sidebar label** — was "Translations" in EN, confusing because the page is multi-tab (Queue / Translations / History / Blacklist). Renamed to "Activity" to match the page's own title.
- **`wanted_search_complete` event** is now registered in `events.catalog` so the recurring `emit_event called with unknown event` warning in prod logs goes away and the SocketIO bridge propagates the event to connected clients.
- **Bottom-nav "99+" badge no longer overlaps adjacent items** — re-anchored the Wanted-tab badge to the icon corner via `left-full -translate-x-1/2`, with `max-w-[28px]` and `pointer-events-none` so it can't bleed into the next slot or steal taps.
- **Default profile renamed in production DB** from "Standart" → "Standard". One-shot SQL fix in production; fresh installs already used "Default" so no seed change needed.

## [0.76.3-beta] - 2026-04-26

### Fixed
- **Profiles & Overrides — Global default and Profile selections now show their settings.** A regression in the empty-state guard hid the detail panel whenever no series or movie had explicit overrides yet, even though Global and Profile scopes always have settings to view and edit. The "No overrides yet" hint is now a small banner above the detail panel rather than a panel-replacement.

### Removed
- **Empty Languages settings page** (`/settings/subtitles/languages`). The page rendered a blank shell since the 0.73 inheritance refactor moved language profiles + per-language defaults to `/settings/profiles`. Sidebar entry "Sprachen & Profile" is gone, the Cmd+K search index drops the orphan, and `/settings/subtitles/languages` now redirects to `/settings/profiles` so any external bookmark still lands somewhere useful.

## [0.76.2-beta] - 2026-04-26

### Added
- **Section TOC navigation on every migrated Settings page** — sticky right-side navigation jumps between sections inside General, About, Automation, Connections, Notifications, Translation, Providers, Subtitles (Scoring/Format/Automation), Hooks, System Hooks, and System.
- **New `/settings/system/diagnostics` sub-page** — observability + maintenance tools (Log Viewer, Disk Monitoring, Cache Management, Integrations, Migration) split out from the main System page so each side stays focused. Cross-link on `/settings/system` points to it.
- **Tooltips on truncated tree items** in Profiles & Overrides — long series/movie/profile names are now readable on hover.

### Changed
- **15 Settings pages migrated to the template scaffold** — every major Settings page now uses one of the three Codex-blessed layouts (FormLayout with section TOC, CollectionLayout for master-detail lists, or RulesLayout for inheritance pages). The right-side TOC enforces a 6-section cap per page; pages that exceed it are split into sub-pages (System, Translation).
- **EN copy in Profiles & Overrides clarified** — "Remove overrides" reads cleaner than the prior "Remove from overrides", confirm text disambiguates series-vs-movie, empty-state mentions both.
- **Dead Events & Hooks redirect deleted from `/settings/system`** — was a stub left over from a Q1 reorganization that just linked to `/settings/notifications`. The actual events have always lived there.

### Tests
- Settings page test mocks upgraded to real-i18n lookup so titleKey-based assertions resolve through the actual `en/settings.json` instead of returning raw keys.

## [0.76.1-beta] - 2026-04-26

### Fixed
- **Series and movies created via the `Subtitle settings →` button no longer show as `#<id>` placeholders in the Profiles & Overrides tree.** They previously had no row in `search_series` / `wanted_items` / `standalone_series`, so the title-lookup fell through to a placeholder. The endpoint now consults a cached Sonarr `/api/v3/series` map (and Radarr `/api/v3/movie` for movies) for any eligible-but-titleless ID — one HTTP call per Arr instance per 5 min, errors swallowed silently so reachability problems never break the tree. Same fallback applied to `/resolved/series/<id>` and `/resolved/movie/<id>` detail-pane headers.

## [0.76.0-beta] - 2026-04-26

### Added
- **Bulk LanguageProfile assignment in the Library page (Phase C).** The Library table and grid now support multi-select via checkboxes; once one or more series are selected, a sticky toolbar appears with a profile dropdown ("Set profile…") that bulk-assigns the chosen profile to every selected item in one round-trip. Selection resets automatically when switching between the Series and Movies tabs. Backend: new `PUT /api/v1/language-profiles/assign-bulk` endpoint (`{type, arr_ids, profile_id}` → `{assigned, failed[]}`) loops the existing single-assign helper so the client can surface partial failures. Reuses the existing `selectedSeries` state already in place from the batch-search flow — no parallel selection model.
- **Tab-switch clears bulk selection** so the Series-tab IDs don't leak into a Movies-bulk-action.

### Changed
- **Library batch-search error path** now surfaces a toast instead of `console.error`-only, matching the rest of the file's UX style.

## [0.75.0-beta] - 2026-04-26

### Added
- **LanguageProfile selector on every Series and Movie detail page (Phase B).** The previously read-only profile pill in `SeriesSettingsPanel` is now an interactive `<select>` dropdown listing every configured language profile (the default profile is suffixed with ★). Picking a different profile fires `PUT /api/v1/language-profiles/assign` and the page refetches. The Phase A `Subtitle settings` card on `MovieDetailPage` gains the same selector above the navigation button. Backend now exposes `profile_id` alongside `profile_name` in both the standalone-series and Sonarr-managed series API responses, and in the movie detail response.

### Changed
- **`useAssignProfile` invalidations widened** so the source page actually re-renders after a profile change (previously only the `/scopes` tree refetched, leaving the dropdown out-of-sync until a manual reload).

## [0.74.0-beta] - 2026-04-26

### Changed
- **Profiles & Overrides UX inverted: SeriesDetail and MovieDetail are now the entry-point for creating per-series/movie overrides.** Previously `/settings/profiles` listed every series Sublarr knew about (~288 on a typical install) which made the tree noisy and the "where do I configure?" answer unclear. Now the page only shows series and movies that have been explicitly added — either via a profile assignment or via a settings row created from the new entry-point. Each SeriesDetail page gains a `Subtitle settings →` button (in `SeriesSettingsPanel`); each MovieDetail page gains a matching card-button. Clicking it idempotently POSTs `/api/v1/profiles-overrides/<type>/<id>/create-override` and navigates to the Settings page with `?scope=<type>:<id>&from=/library/series/<id>` (or `/movies/<id>`). The Settings page renders a `← Back to <name>` link at the top of the detail pane when `from` is present.
- **`/api/v1/profiles-overrides/scopes` filtered to explicit overrides only.** Series IDs now come exclusively from `series_settings` rows and `series_language_profiles` mappings (not `search_series`, `wanted_items` or `standalone_series`); same for movies. Title lookup still uses the broader cache so display names are pretty.

### Added
- **`POST /api/v1/profiles-overrides/<type>/<id>/create-override`** — idempotent. Inserts an empty `series_settings` / `movie_settings` row so the scope appears in the tree without setting any values.
- **`DELETE /api/v1/profiles-overrides/<type>/<id>`** — drops the entire settings row (the inverse of create-override). Surfaced in the UI as the new `Remove series from overrides` button at the footer of the detail pane (alongside the existing `Reset all overrides` which only NULLs the override columns but keeps the row).
- **Empty-state hint** on `/settings/profiles` when no series/movies have explicit overrides yet — guides the user to open a Library entry and use the new entry-point.
- **Centralised navigation helpers** in `frontend/src/lib/routes.ts` (`profilesScopeUrl`, `seriesDetailUrl`, `movieDetailUrl`) so future Settings-route restructuring touches one file.

### Deferred to Phase B / C (separate releases)
- LanguageProfile selector inside SeriesDetail / MovieDetail ("which profile does this series use").
- Bulk profile-assignment in the Library / Movies list (multi-select toolbar action).

## [0.73.2-beta] - 2026-04-26

### Fixed
- **Clicking a series in the Profiles & Overrides tree 404'd.** The `/resolved/series/<id>` endpoint required a `SeriesLanguageProfile` mapping or a `SeriesSettings` row to consider a series "known", but `/scopes` (after the 0.73.1 fix) lists every series that exists in `search_series`, `wanted_items` or `standalone_series` even without a mapping or settings row — so the tree showed series you couldn't open. Both `/resolved/series/<id>` and `/resolved/movie/<id>` now check the same broader source set as `/scopes` and look up titles from `search_series` / `standalone_series` / `standalone_movies` instead of the non-existent master tables.

## [0.73.1-beta] - 2026-04-26

### Fixed
- **Profiles & Overrides scope tree was empty.** `GET /api/v1/profiles-overrides/scopes` queried a non-existent `series` / `movies` master table and silently returned an empty list, so the new page only showed Global + Profile nodes — every Series/Movie scope was unreachable. Sublarr does not own that table (Sonarr/Radarr do), so the endpoint now aggregates series and movie IDs from `search_series`, `standalone_series` / `standalone_movies`, `wanted_items`, `series_settings` / `movie_settings` and the profile-mapping tables, falling back to `#<id>` when no cached title is available.
- **"overridden" pill made no sense at Global scope.** Every row at the Global scope was tagged `overridden`, which is contradictory — Global is the default, not an override. The `InheritanceRow` primitive now supports five honest states (`default`, `set`, `inherited`, `overridden`, `n/a`) and the Profiles & Overrides detail pane picks the right one per (scope, field): Global rows are tagged `default`, profile-only fields show `set here` instead of `overridden`, and series-only fields viewed at Profile scope are tagged `n/a` and greyed out (no Override button).

## [0.73.0-beta] - 2026-04-26

### Added
- **Profiles & Overrides Settings page.** New top-level `/settings/profiles` route renders the Codex Template C (RulesLayout) scope tree (Global → LanguageProfile → Series/Movie). Browse what each setting resolves to at every scope, override per-series and per-movie inline. Twelve inheritable settings are exposed: `cleanup_foreign_tracks`, `forced_preference`, `hi_preference`, `forced_scoring`, `target_languages`, `cutoff_language`, `must_contain`, `must_not_contain`, `audio_exclude_languages`, `preferred_audio_track_index`, `priority_override` and `min_attempts_per_day`.
- **Per-movie override table.** New `movie_settings` table mirrors `series_settings` (minus the anime-specific `absolute_order`). Movies can now override the same twelve fields as series — previously only Sonarr-managed series had any overrides.
- **Eight new `series_settings` override columns.** `forced_preference_override`, `hi_preference_override`, `forced_scoring_override`, `target_languages_override`, `cutoff_language_override`, `must_contain_override`, `must_not_contain_override`, `audio_exclude_languages_override`. NULL means inherit from the assigned LanguageProfile (which inherits from the global config).
- **`/api/v1/profiles-overrides/` blueprint.** Eight endpoints: `GET /scopes` (full tree), `GET /resolved/<type>/<id>` (4 variants for global/profile/series/movie), `PATCH /series/<id>` and `PATCH /movie/<id>` to set or clear an override, plus matching `POST .../reset` endpoints to wipe all overrides at once. PATCH bodies are Pydantic-validated against per-field whitelists (enums, ISO-2 language codes, JSON arrays).
- **Settings template trio complete.** General is now the FormLayout reference, Providers the CollectionLayout reference, Profiles & Overrides the RulesLayout reference. Three Codex layout templates plus shared primitives (InheritanceRow, BudgetBar, ApiKeyField, ConnectionTest, HealthRail, TriStateToggle) are ready for every future Settings page migration via the Hybrid-Ratchet rule (any new or touched page MUST use a template).

### Changed
- **General Settings → FormLayout.** Refactored as the first Template B reference page with section anchors and scroll-spy navigation. No behaviour change.
- **Providers Settings → CollectionLayout.** Master-list of providers on the left, inline detail editor on the right, optional health rail derived from `useProviderHealth`. Replaces the legacy tile-grid + modal-on-click flow. Drag-drop reorder still works; selection is URL-addressable via `?id=`. Global provider tuning (Marketplace, Anti-Captcha, Cache, Download Limits, Engine) keeps its existing layout below the new collection view for now.
- **Profile CRUD absorbed into the new page.** Add/Edit/Delete profile actions live in the scope-tree header menu of the Profiles & Overrides page. The old standalone `/language-profiles` route 301-redirects to `/settings/profiles`, and the `LanguageProfilesTab` inside Subtitles-Settings has been removed.

### Fixed
- **Latent crash on providers without `config_fields`.** Defensive null-fallback added to the new inline provider editor; the bug was masked by the legacy modal-on-click pattern, but matters now that the inline detail renders on every page-load.

### Tests
- 36 new backend tests across resolver, schemas, routes, models and migration files.
- ~24 new frontend tests across hooks, primitives, widgets and the new page.

## [0.72.0-beta] - 2026-04-24

### Added
- **Per-series foreign-track cleanup override.** The Series Settings Panel now exposes a three-state toggle (Inherit / Always / Never) for the `cleanup_foreign_tracks` policy. Inherit follows the global default from Settings → Subtitle Automation; Always/Never force the per-series behavior. The 'Inherit' label also shows the resolved effective state ('Inherit (on)' / 'Inherit (off)') so users see what the global default currently produces without having to leave the page. Backed by a new tri-state validator on `PATCH /api/v1/series/<id>/settings` that strictly rejects non-boolean values (including integer coercions).
- **Series-detail API surfaces the cleanup policy.** `GET /api/v1/library/series/<id>` now returns two new fields: `cleanup_foreign_tracks_override` (the raw `SeriesSettings` column value — `true`/`false`/`null` meaning inherit) and `cleanup_foreign_tracks_effective` (the resolved policy after applying the global default via `services.foreign_track_cleanup.should_cleanup_foreign_tracks`). Works for both Sonarr-managed and standalone-library series.

### Fixed
- **Dashboard StatusStripe no longer shows 'Paused' 99% of the time.** Previously the stripe label used a 2-state boolean (`is_scanning || is_searching`), so the brief scan/search windows flipped to 'Active' and the rest of the time showed 'Paused' — which users read as 'automation is disabled'. Replaced with a 3-state machine (`active` / `idle` / `paused`) that reads the real `wanted_scanner` + `wanted_search` scheduler-job state. 'Idle' is the new honest label for 'armed, waiting for next run' — shown with `var(--text-muted)` grey. 'Paused' is now reserved for the genuine case where both jobs are manually paused — shown with `var(--warning)` yellow to signal a deliberate user action. The real-time running state keeps the green pulse. New i18n keys: `statusStripe.idle` ('READY' / 'BEREIT'), plus a screen-reader-friendly `aria-live='polite'` region and `aria-label` with the full state.

### Tests
- +15 new tests (4 pytest for series-detail response shape, 6 pytest + 6 RTL for the per-series cleanup override, 3 RTL for the SubtitleAutomationPage status card that shipped in 0.71.0, 6 RTL for the 3-state StatusStripe logic).

## [0.71.1-beta] - 2026-04-24

### Fixed
- **Subtitle Automation migration is now idempotent.** The 0.71.0 `subtitle_automation_schema` Alembic migration used unguarded `CREATE TABLE` / `ADD COLUMN` statements that failed on re-runs against a partially-upgraded database. Added `IF NOT EXISTS` guards on table creation plus column-existence checks via `inspector.get_columns()` before the `ALTER TABLE ... ADD COLUMN` so the migration can be re-applied safely.
- **Wanted-scanner soft-timeout false alarms on large libraries.** Full library scans on ~3000-item libraries routinely run 30+ min and tripped the 600 s monitoring timeout even though the scan itself completed successfully (observed 2026-04-24 on prod: full scan completed in 2246 s with +4 added, ~2967 updated, -10 removed — but `scheduler_job_runs` recorded a spurious `timeout` status 27 min earlier). The `wanted_scanner` job timeout has been raised from 600 s to 3600 s. No functional change to the scan itself — this only stops the monitoring layer from flagging successful long scans as failures.

## [0.71.0-beta] - 2026-04-21

### Added
- **Subtitle Automation — unified pipeline for embedded extract, SDH, and cleanup.** New Settings → Automation → Subtitle Automation page exposes a master toggle plus granular sub-toggles for the drain worker, SDH source tolerance, and foreign-track cleanup. When enabled, the scanner enqueues newly-discovered embedded tracks into a new persistent `subtitle_automation_queue` table; the drain worker (registered as APScheduler job `subtitle_automation`, default cadence 2 min, configurable) pulls rows and extracts embedded subtitles into sidecars with exponential backoff on failure (5m → 15m → 1h → 6h → 24h, capped). `FileNotFoundError` treated as terminal failure (no retry). Live status card shows queue counts (`pending/running/failed/done`), last run, last error, and a one-click Run-now button.
- **Persistent drain queue with atomic claim.** New `SubtitleAutomationQueueRepository` exposes `enqueue` (idempotent by `wanted_item_id`; re-enqueue of a `done` row resets to `pending`), `claim_next` (optimistic-lock transition to `running`, works on both SQLite and Postgres without dialect-specific SQL), `mark_done`, `mark_failed(error, next_retry_at)`, and `get_counts`.
- **SDH source tolerance.** `is_sdh_stream` helper in `ass_probe.py` detects SDH/CC/HI via word-boundary regex on track titles plus the ffprobe `disposition.hearing_impaired` flag. `EmbeddedSubtitlesProvider.search` applies a configurable score penalty (default 5) so a non-SDH track wins a tie while SDH remains a valid source by default — necessary because Marvel/Disney rips ship English only as SDH. `embedded_allow_sdh=False` drops SDH tracks from the candidate pool entirely.
- **Foreign-track cleanup helper.** New `remux.remove_foreign_subtitle_streams` strips subtitle streams whose language is not in the target-language set after a successful target-language extraction. Uses the existing `remove_subtitle_streams` path so backups-to-trash semantics are preserved — nothing is hard-deleted. Opt-in globally (`cleanup_foreign_tracks_default`, default off) with per-series override (`SeriesSettings.cleanup_foreign_tracks`, nullable). `cleanup_foreign_tracks_keep_und` preserves `language=und` tracks when cleanup runs.
- **Status + run-now API.** `GET /api/v1/wanted/automation/status` returns the dashboard payload. `POST /api/v1/wanted/automation/run-now` triggers a synchronous drain (max 25 items per call). Master-toggle-off returns `status="disabled"` rather than a 500.
- **Standalone series display alignment.** `_get_standalone_series_detail` now merges `wanted_items.existing_sub` (`embedded_srt` / `embedded_ass`) as a fallback when the filesystem sidecar is absent, mirroring the Sonarr path. Standalone series with only embedded tracks no longer render red pills for languages that already exist in the container.

### Changed
- **Scanner auto-extract routes through the new queue when automation is enabled.** `_WantedScanSourcesMixin._maybe_auto_extract` now routes through `subtitle_automation_queue` when `subtitle_automation_enabled` is on and the target language can be resolved; falls back to the legacy synchronous inline-extract path (gated by `wanted_auto_extract`) when the master toggle is off, the lookup fails, or enqueue raises. Scanner stays fast — enqueue is O(1) and drain happens asynchronously.
- **7 new config keys** exposed via the ScanningSettings grouped view (so `/api/v1/config` reads/writes work without per-key plumbing): `subtitle_automation_enabled` (false), `subtitle_automation_queue_enabled` (true), `subtitle_automation_drain_interval_minutes` (2), `embedded_allow_sdh` (true), `embedded_sdh_penalty` (5), `cleanup_foreign_tracks_default` (false), `cleanup_foreign_tracks_keep_und` (false). All respect the `SUBLARR_` env-var prefix.

### Migration
- `a1b1c1d1e1f1` — adds nullable `series_settings.cleanup_foreign_tracks` (`NULL` = inherit global default) and creates the new `subtitle_automation_queue` table with UNIQUE(`wanted_item_id`) and composite index `(state, next_retry_at)` for drain lookups. PG-tolerant with `IF NOT EXISTS` on the added column.

### Tests
- 89 new tests across 8 test modules (TDD, one file per phase): schema (10), config (11), queue repository (13), drain runner + scheduler (21), scanner enqueue wiring (6), SDH tolerance (12), foreign-track cleanup (9), status API (5), standalone display (2).

## [0.70.4-beta] - 2026-04-20

### Fixed
- **Plan A3 follow-up — Ollama CJK-hallucination retry reintroduced.** The A1 LLMBackend consolidation dropped Ollama's CJK-specific retry. Qwen2.5 and similar multilingual LLMs occasionally drift into Chinese characters when translating between non-CJK languages. `OllamaBackend._verify_line_count` now overrides the base-class retry to add a post-line-count CJK scan via `has_cjk_hallucination()`. On detection, one retry fires with `is_retry=True` (strict prompt). Retry result accepted if clean; otherwise keep original as best-effort — a partially-tainted translation is more useful than failing the job outright. Token counters sum across both attempts regardless of outcome. 3 new tests.
- **i18n batches 1–9 reconstruction — 29 corrupted function signatures restored + 50+ missing useTranslation hooks wired.** A bug in the batch-i18n tooling overwrote component signatures with `\x01  const { t } = useTranslation(...)` lines, breaking `vite build` on master. Reconstruction restores the overwritten signatures (preserving the legitimate string-wrapping work), places hooks correctly inside function bodies, removes duplicate declarations, and fixes a handful of rules-of-hooks violations (useTranslation called inside map/useEffect/conditional). Missing `useTranslation` imports added to 4 files. Test setup (`src/test/setup.ts`) now imports `@/i18n` so render assertions resolve real locale values. Build, tsc, and ESLint now green; frontend suite 837/839 (2 pre-existing SchedulerPage failures unrelated).

## [0.70.3-beta] - 2026-04-20

### Fixed
- **Plan A3 follow-up — Claude cache-token pricing correctly bills at 0.1× for reads and 1.25× for writes.** Previously `cache_read_input_tokens` was summed into `tokens_in` and billed at the full input rate, overstating costs by up to 10× when Anthropic's prompt-cache discount applied. Now `LLMResponse` carries `cache_read_tokens` + `cache_write_tokens` separately, and `calculate_llm_cost_micro_usd()` bills them at 0.1× (90% read discount) and 1.25× (write premium) relative to the fresh-input rate — exactly matching Anthropic's pricing. Non-caching backends are unaffected (defaults of 0 on both new fields). 4 new cost-tracker tests pin the arithmetic including a realistic 10k-cached-token scenario.

### Non-issues / closed follow-ups
- **Plan A4 Ollama context-windowing** — already correctly skipped by design (V8/V9 fine-tune prompt format is fixed; lookback/lookahead would drift from training distribution). No change needed.
- **Plan A4 OpenAI-Compat context-windowing** — already supports lookback/lookahead (prepends to user prompt). No change needed.

## [0.70.2-beta] - 2026-04-20

### Fixed
- **Plan A1 follow-up — TranslationMemory `backend` column fully wired.** The A1 `translation_events` migration added a `backend` column to the existing `translation_memory` table but the ORM model never exposed it, and the backend filter on `POST /api/v1/translation/memory/purge` had been dropped. Now: `TranslationMemory.backend` is a `Mapped[str | None]` column; `store_translation_cache()` accepts a `backend=` kwarg at every layer (repository, `db.translation` wrapper, `translator/cache.py::_store_translations_in_cache`, `translator/manager.py` passes `result.backend_name`); purge endpoint accepts a `"backend"` filter in the request body. 3 new tests cover field persistence, None default, upsert updating backend.

## [0.70.1-beta] - 2026-04-20

### Fixed
- **Plan B6 follow-up — Post-processing ops are now actually configurable.** B6 shipped the curated-ops pipeline with 8 ops, but per-op config (webhook URL, Discord webhook URL, Plex/Emby/Jellyfin base_url + token/api_key) was not yet wired — every configurable op failed at runtime with "not configured". Each op now declares a `config_schema` (field name, label, type, required, default). Config is stored in `config_entries` keyed as `post_processing.op.<op_id>.<field>`. The pipeline calls `_configure_op_instance()` before `execute()` to populate the op's attributes from the DB. New API endpoints `GET/PUT /api/v1/post-processing/ops/<op_id>/config` with password-field masking on GET. Frontend Settings → Post-Processing tab gains a per-op config form. 35 new backend tests + 37 regression tests green.

## [0.70.0-beta] - 2026-04-19

### Added
- **Plan B Phase 7 — Multi-engine sync orchestrator** — New `backend/services/sync_engines/` package with `BaseSyncEngine` ABC + `SyncOrchestrator` fallback chain + per-engine timeout + sanity threshold (60 s default). Existing ffsubsync + alass logic refactored into named engine classes (`FfsubsyncEngine`, `AlassEngine`); legacy `sync_with_ffsubsync` / `sync_with_alass` functions preserved unchanged for backward compat with CLI + existing routes (dict shape + `shift_ms` key stay stable). New `sync_job_runs` audit table records every orchestrated engine attempt (engine, status, offset_ms, duration_ms, subtitle_path, video_path, reason, created_at) — queryable via `/api/v1/sync/runs`. New Settings → Sync Engines informational tab shows engine availability + sanity threshold. Opens the door for dropping in new engines (nanosync, LLM-assisted) without changing the orchestrator. 16 new backend tests + 68 regression tests green.

### Changed — Plan B scope notes
- **B7 engines scope reduced** — Spec listed 4 engines (ffsubsync, alass, nanosync, LLM-assisted). `nanosync` and LLM-assisted sync require research-grade algorithm development; B7 ships the architecture + the 2 existing engines refactored into the pattern. Future phases can drop in new engines without touching the orchestrator.
- **Legacy sync-function routes not migrated** — The HTTP routes `/tools/auto-sync` + `/video-sync` still call the legacy `sync_with_ffsubsync` / `sync_with_alass` functions directly (bypassing the orchestrator). A follow-up B7.1 can migrate these callers to `get_default_orchestrator().sync(...)` — no urgency since behavior is identical.

### Plan B Progress — COMPLETE 🎉
- Phase B1 — Subliminal vendor foundation: **shipped (0.64.0-beta)**
- Phase B2 — Full Subliminal provider adoption: **shipped (0.65.0-beta)**
- Phase B3 — Granular blacklist: **shipped (0.66.0-beta)** (Subzero merge deferred)
- Phase B4 — Scoring penalty rule pipeline: **shipped (0.67.0-beta)**
- Phase B5 — SRT repair + embedded hardening: **shipped (0.68.0-beta)**
- Phase B6 — Post-processing pipeline: **shipped (0.69.0-beta)**
- Phase B7 — Multi-engine sync orchestrator: **shipped (0.70.0-beta)** — **Plan B complete.**

After this phase, Sublarr has Bazarr-grade delivery quality: 29 subtitle providers, named-class penalty scoring pipeline, SRT repair on every save path, embedded track-selection hardening, post-processing pipeline with 8 ops + opt-in shell escape, multi-engine sync orchestrator with fallback + audit.

## [0.69.0-beta] - 2026-04-19

### Added
- **Plan B Phase 6 — Post-processing pipeline** — New package `backend/post_processing/` firing on three save triggers (`after_download`, `after_translate`, `after_sync`). Eight built-in ops: `strip_html`, `remove_bom`, `convert_encoding`, `webhook` (SSRF-protected via `validate_service_url`), `discord_notify`, `plex_refresh`, `emby_refresh`, `jellyfin_refresh`. Opt-in shell escape hatch behind `SUBLARR_ALLOW_SHELL_SCRIPTS=true` env flag — shlex-quoted substitution, 30-second timeout, PATH-only env, stdout+stderr captured to audit. New `post_processing_runs` audit table (alembic migration) records every pipeline run with per-op outcome + duration. Pipeline runs on a dedicated 2-worker thread pool so request handlers aren't blocked. New Settings → Post-Processing tab. Endpoints at `/api/v1/post-processing/{ops,config,runs}`. 40 new backend tests.

### Plan B Progress
- Phase B6 — Post-processing pipeline: **shipped**

## [0.68.0-beta] - 2026-04-19

### Added
- **Plan B Phase 5 — Subtitle repair + embedded track-selection** — New `backend/subtitle_repair.py` module with pure repair functions that run on every save path (provider download via `save_subtitle()`, embedded extract, post-translate save in SRT/ASS flows). Five defect classes handled: UTF-8 BOM at file start; wrong newline encoding (CRLFCRLF, lone CR); invalid millisecond decimals in SRT timestamps (e.g. `00:00:01,4` → `00:00:01,400`); overlapping cues (clamps earlier cue's end to next start minus 1ms, drops if clamp produces zero-duration); encoding mis-detection (Windows-1252 mislabeled UTF-8 recovered via chardet fallback). Embedded-extraction now ranks candidate tracks by `(language, forced, HI)` flags — forced query boosts forced tracks (+15) and penalizes mismatches (-5); HI-preferred boosts SDH/CC tracks (+10); HI-excluded kills them (-999). Opt-outable via new `enable_subtitle_repair=True` setting. 11 new backend tests + 182 regression tests green.

### Plan B Progress
- Phase B5 — SRT repair + embedded hardening: **shipped**

## [0.67.0-beta] - 2026-04-19

### Added
- **Plan B Phase 4 — Scoring penalty rule pipeline** — Introduced a named-class `PenaltyRule` pipeline into subtitle scoring. 15 rules total: 10 ports of existing Sublarr behaviour (release_group / source / audio_codec / resolution / video_codec match; ASS format bonus; HI + forced preferences prefer / exclude-or-only kills) + 5 new Bazarr-equivalent opt-in rules (loose release-group substring match; source-hierarchy penalty for WEB-DL-for-BluRay-request; year off-by-one tolerance; codec-upgrade mismatch penalty; machine-translation penalty). Weights persist in `scoring_weights` via a new `score_type="penalty_rule"` discriminator with default-preserving merge. New opt-in rules default to weight=0 so existing scoring output is unchanged on deploy — operators toggle rules in Settings → Scoring → Penalty Rules. Exposes `/api/v1/scoring/penalty-rules` (GET + PUT per rule). 26 new backend tests + 85 regression tests green.

### Changed — Plan B scope note
- **B4 rescoped from "~30 rules" to 15 rules** — Sublarr's existing `compute_score()` already implemented most Bazarr-equivalent matching behaviour via the EPISODE_SCORES / MOVIE_SCORES weight maps. The real gap was naming + introspection + a handful of missing edge-case rules (codec-upgrade detection, source hierarchy, loose release-group matching, MT penalty, year off-by-one). The 15 shipped rules cover that gap honestly.

### Plan B Progress
- Phase B4 — Scoring penalty rule pipeline: **shipped**

## [0.66.0-beta] - 2026-04-19

### Added
- **Plan B Phase 3 — Granular blacklist (per-provider + file-hash)** — Extended the subtitle blacklist with a `file_hash` (VARCHAR(64)) dimension so retries can be suppressed for "any subtitle with hash H from provider Y", catching re-uploaded duplicates in addition to the existing per-subtitle-ID path. Alembic migration `9e36be515063` adds the column + partial UNIQUE index `(provider_name, file_hash) WHERE file_hash IS NOT NULL`. Repository gains `is_blacklisted_by_hash()` and an extended `is_blacklisted(provider, subtitle_id=None, file_hash=None)` accepting either discriminator. API POST accepts + returns `file_hash`; Blacklist page in Settings shows a truncated Hash column with full-hash tooltip. EN+DE i18n updated. 8 new tests green, no regression in existing blacklist tests.

### Changed — Plan B scope note
- **B3 Subzero selective merge deferred** — Cherry-picking 3-5 providers from the `subliminal_patch` fork (argenteam, assrt, subdivx, wizdom, etc.) proved deeper than the spec estimated: those providers inherit from Subzero-patched base classes, requiring either vendoring the entire monkey-patch set or porting each provider to vanilla Subliminal's `Provider` interface. With 29 providers already registered after B2 (comfortably past Bazarr's core set), the Subzero cherry-pick is deferred; it can re-open as a post-Plan-B follow-up if operators request the language-niche coverage (Spanish/Hungarian/Hebrew/Greek).

### Plan B Progress
- Phase B3 — Granular blacklist: **shipped** (Subzero merge deferred)

## [0.65.0-beta] - 2026-04-19

### Added
- **Plan B Phase 2 — Full Subliminal provider adoption** — Registered the remaining 6 Subliminal providers via the B1 adapter: `addic7ed_subliminal`, `gestdown_subliminal`, `napiprojekt_subliminal`, `opensubtitlescom_subliminal`, `podnapisi_subliminal`, `tvsubtitles_subliminal`. Two are net-new to Sublarr (napiprojekt, opensubtitlescom REST API), four are alternative Subliminal-flavor implementations of existing native providers (addic7ed, gestdown, podnapisi, tvsubtitles). Provider count: 17 → 23. 13 new parametrized tests green. Scope note: vanilla Subliminal 2.2.0 vendors 7 providers (not the ~20 the Plan B spec estimated — that number was Bazarr post-Subzero). The "≥35 providers after Plan B" target depends on B3's Subzero selective merge.

### Plan B Progress
- Phase B2 — Full Subliminal provider adoption: **shipped**

## [0.64.0-beta] - 2026-04-19

### Added
- **Plan B Phase 1 — Subliminal vendor foundation** — Vendored Subliminal 2.2.0 and babelfish 0.6.1 into `backend/providers/_vendor/`. Added `SubliminalProviderAdapter` shim that wraps any Subliminal provider as a native Sublarr `SubtitleProvider`, converting between Sublarr's `VideoQuery` / `SubtitleResult` dataclasses and Subliminal's `Video` / `Subtitle` types. Registered `opensubtitles_subliminal` as the pilot flavor (XML-RPC, distinct from Sublarr's native `opensubtitles_fetch` REST implementation). New pip deps: `chardet`, `dogpile.cache`, `pysrt`, `stevedore`. 17 new tests green. First step toward Bazarr-grade provider coverage — the remaining ~19 Subliminal providers come online in Phase B2.

### Plan B Progress
- Phase B1 — Subliminal vendor foundation: **shipped**

## [0.63.0-beta] - 2026-04-19

### Added — 4 new translation backends (Lingarr parity reached)
- **Mistral** — LLM via OpenAI-compat endpoint `api.mistral.ai`. Default model `mistral-large-latest` at $2.00/$6.00 per 1M tokens; `mistral-small-latest` as cheaper alternative at $0.20/$0.60.
- **OpenAI ChatGPT (native)** — LLM via OpenAI's official endpoint. Default `gpt-4o-mini` at $0.15/$0.60 per 1M tokens; `gpt-4o` at $2.50/$10.00. Distinct from the existing `openai_compat` backend (which accepts any OpenAI-compatible base URL) — ChatGPT is the opinionated "just use OpenAI" default.
- **Azure Translator** — char-priced REST API at `api.cognitive.microsofttranslator.com`. $10/1M characters. Config fields: `api_key` + `region` (default `westeurope`). Batch-friendly, no LLM prompt overhead.
- **MyMemory** — free-tier char-priced API with optional `email` field to raise daily quota from 1k → 10k words. Per-line GET requests (no batch endpoint on the server side). Cost always $0.
- **Total backends: 12** — 5 LLM (Ollama, OpenAI-compat, Claude, Gemini, DeepSeek, Mistral, ChatGPT = 7 LLM counting both) + 5 char-priced (DeepL, Google, LibreTranslate, Azure, MyMemory). This reaches Lingarr parity on backend breadth.
- All 4 new backends auto-register with `TranslationManager` via try/except ImportError so missing optional deps don't break startup.

### Tests
- +34 new backend tests (9 Mistral + 9 ChatGPT + 8 Azure + 8 MyMemory).
- Full scheduler + translation suite: 294 tests green.

### Plan A — Translation Platform — COMPLETE
This version completes Plan A's 5-phase roadmap:
- A1 Telemetry foundation (0.59.0-beta)
- A2 Queue Dashboard (0.60.0-beta)
- A3 Claude + Gemini + DeepSeek (0.61.0-beta)
- A4 Context-window pre-chunking (0.62.0-beta)
- A5 Azure + Mistral + MyMemory + ChatGPT (**this version**)

## [0.62.0-beta] - 2026-04-19

### Added
- **Context-aware LLM translation** — New `context_windower` module produces `ContextChunk(lookback, batch, lookahead, batch_start_index)` tuples. When translating subtitles in multiple chunks, the LLM now sees up to 10 surrounding lines **before** and 5 lines **after** its current batch (defaults) as context in the system prompt, with an explicit instruction "do NOT translate or repeat". Resolves pronoun ambiguity ("he said"), terminology drift (character names re-transliterated across batches), and narrative coherence across batch boundaries. Token overhead: ~300 extra input tokens per 50-line batch — acceptable for the quality gain, and free when Anthropic's prompt caching is active.
- **Three new config fields** — `translation_context_enabled` (default `true`), `translation_context_lookback_lines` (default `10`, range 0–50), `translation_context_lookahead_lines` (default `5`, range 0–50).
- **LLMBackend + TranslationBackend accept keyword-only `lookback`/`lookahead`** — threaded through `translate_with_fallback` → `translate_batch` → `_assemble_messages`. Non-LLM backends (DeepL, Google, LibreTranslate) accept but ignore the kwargs; only LLMBackend subclasses (Claude, Gemini, DeepSeek, plus Ollama/OpenAI-compat if their overridden `_assemble_messages` is later updated) actually consume the context.

### Tests
- +15 new tests (12 for context_windower, 3 for translator/manager integration).
- Full suite: 174 tests green, no regressions in existing translation / scheduler tests.

## [0.61.0-beta] - 2026-04-19

### Added
- **Anthropic Claude translation backend** — New `ClaudeBackend` integrates Anthropic's Claude models (sonnet-4-6, opus-4-7, haiku-4-5). Uses the official `anthropic` Python SDK. System prompts are wrapped with `cache_control: {type: "ephemeral"}` to enable Anthropic's prompt-caching feature — for Sublarr's use case (identical system prompt across every batch) this produces a ~90% cost reduction on the system portion of the token bill after the first request warms the cache. Subtitle refusals via `stop_reason=refusal` surface as the standard `ContentFilterError`.
- **Google Gemini translation backend** — New `GeminiBackend` integrates Gemini 2.5 Pro / Flash via REST (no SDK dependency). Converts OpenAI-style messages to Gemini's `systemInstruction` + `contents[].parts[]` shape, passes the API key as `?key=...` query param, and maps `finishReason=SAFETY` to the standard `ContentFilterError`.
- **DeepSeek translation backend** — New `DeepSeekBackend` integrates DeepSeek Chat + Coder models via OpenAI-compatible API. Lowest-cost LLM in the stack at $0.14/$0.28 per 1M tokens (in/out) — useful default for high-volume translation where Claude/Gemini cost becomes significant.
- **Registered out of the box** — All three backends are auto-registered with `TranslationManager` at startup (graceful degradation if the `anthropic` SDK is missing). They appear in **Settings → Translation → Backends** with API-key + model fields; `/api/v1/translation/concurrency` now lists 8 backends (5 LLM + 3 char-priced).

### Tests
- +27 new tests (9 per new backend) covering construction, request shape, response parsing, token counting, content-filter/refusal mapping, auth style, cost calculation, and end-to-end translate_batch via mocked clients.
- Full scheduler + translation suite: 241 tests green.

### Dependencies
- `anthropic>=0.39,<1.0` added to `backend/requirements.txt` (required for `ClaudeBackend`).

## [0.60.0-beta] - 2026-04-19

### Added
- **Live Translation Queue dashboard** — New **Settings → Translation → Queue** page shows active translation jobs with per-batch progress bars, ETA, live cost accrual, and a Cancel button. A "Recent" section lists the last 20 finished jobs from this process's memory with status/duration/cost. Polls every 3 seconds.
- **`QueueState` in-memory tracker** — New thread-safe registry (`backend/translation/queue_state.py`) populated by the translation pipeline as jobs start/progress/finish. Active snapshot includes progress (`done`/`total`/`pct`), ETA (computed from observed lines/second), cost-so-far in micro-USD, and a `cancel_requested` flag. Recent buffer caps at 20 jobs via `deque(maxlen=20)`.
- **Best-effort job cancellation** — `POST /api/v1/translation/queue/<job_id>/cancel` sets a flag that `LLMBackend.translate_batch` checks before acquiring the concurrency slot. In-flight batches are not interrupted (the current API call completes), but subsequent batches are skipped — translation ends with `status="cancelled"` and full partial cost is logged. Returns 202 on first call, 409 on double-cancel, 404 on unknown job.
- **`JobCancelledError` in LLMBackend** — new exception class; `translate_batch` now accepts a `job_id: str | None` parameter and raises `JobCancelledError` if the corresponding `QueueState` entry is cancelled. Event is written with `status="cancelled"` before re-raising.
- **Admin audit logging for cancels** — same `translation_admin_action` pattern as A1's purge/concurrency mutations; `action=cancel-job job_id=<id> actor=<api-key-fp>`.

### Tests
- +16 new backend tests (QueueState tracker + /queue + /cancel routes + LLMBackend cancel integration).
- +3 new frontend component tests for QueueDashboard.
- Full scheduler + translation suite: 246 tests green.

## [0.59.0-beta] - 2026-04-19

### Added
- **Translation Cost & Memory page** — New **Settings → Translation → Cost & Memory** surfaces per-backend cost aggregation (today / 7d / 30d), a per-backend breakdown table with event count, average latency and error rate, and Translation Memory statistics (row count, disk size, 7-day cache hit-rate). Operators can purge TM entries older than N days directly from the page with a confirmation and toast feedback. First phase (A1) of the Lingarr-parity translation-platform roadmap.
- **Per-backend concurrency control** — Each translation backend card now exposes a concurrency slider (1–20 slots) that takes effect immediately. Backend-specific rate-limit or throughput characteristics (OpenAI: higher; MyMemory: 1) can now be tuned per backend without redeploying.
- **Integer micro-USD cost tracking** — Every `translate_batch` call now writes a row to the new `translation_events` table (populated by the `LLMBackend` base class and the `write_translation_event` helper). Costs are stored as integer micro-USD (1 USD = 1,000,000 micro-USD) to avoid float drift across aggregation of millions of events. Price sheet is code-owned (`backend/translation/price_sheet.py`) and covers Claude, Gemini, DeepSeek, OpenAI, Mistral, ChatGPT, plus char-priced DeepL / Google / Azure / LibreTranslate / MyMemory.
- **LLMBackend base class** — New shared base for LLM-based translation backends (`backend/translation/llm_base.py`). Concentrates concurrency acquisition, prompt assembly, line-count retry, cost calculation, and event logging in one place. OllamaBackend and OpenAICompatBackend now inherit from it; subsequent phases (A3) will add Claude / Gemini / DeepSeek on top with ~120 LOC each.
- **Prometheus translation metrics** — `/api/v1/metrics` now exposes `translation_cost_micro_usd_total{backend,status}`, `translation_tokens_total{backend,direction}`, `translation_cache_hits_total{backend}`, `translation_latency_seconds{backend}`, `translation_concurrency_in_use{backend}`, and `translation_concurrency_limit{backend}`.
- **Nightly translation_events retention** — New `translation_events_cleanup` JobSpec runs daily at 03:30 UTC and deletes rows older than `translation_events_retention_days` (default 90, range 7–365). Surfaces on the existing Scheduler page alongside the other 7 cron jobs.
- **Read-only translation admin API** — Three new GET endpoints: `/api/v1/translation/cost`, `/cost/by-backend?window=7d`, `/memory/stats` — plus `POST /memory/purge` and `GET/PATCH /concurrency/<backend>` for mutations. Every mutation writes a `translation_admin_action` audit log line with the API-key fingerprint.

### Tests
- +33 new backend tests (price_sheet, cost_tracker, TranslationEvent model + migration, BackendConcurrency, write_translation_event, LLMBackend base class, retention cron, cost + memory routes).
- +3 frontend component tests for CostMemoryPage.
- Fixed pre-existing Phase 5 scheduler migration test isolation issue caused by new ORM tables (test fixture now drops translation tables before the stamp).
- Full scheduler + translation suite: 233 tests green.

## [0.58.1-beta] - 2026-04-19

### Changed
- **Filesystem watchers now use the shared debouncer utility** — Extracted the `threading.Timer`-based debounce machinery from `PluginFileWatcher` (plugin hot-reload) and `MediaFileWatcher` (standalone media directory scanning) into a new `utils/debouncer.py` module. Provides `DebouncedCallback` (single trailing-edge timer) and `KeyedDebouncedCallback` (per-path independent timers), both with correct cancel-before-reassign semantics and idempotent `shutdown()`. This eliminates the last Timer-leak bug class from Sublarr's codebase and closes the related regression pattern documented in the team's memory.

### Tests
- +13 new tests for the debouncer utility (cancellation, shutdown idempotency, concurrent thread safety across 500 triggers, per-key independence).
- 148/148 scheduler + watcher tests green across all suites.

## [0.58.0-beta] - 2026-04-19

### Changed
- **All recurring background jobs migrated to APScheduler** — The four legacy `threading.Timer`-based schedulers (`cleanup_scheduler`, `upgrade_scheduler`, `anidb_sync`, `wanted_scanner_scheduler`) have been replaced by APScheduler `JobSpec`s registered at startup. The **Settings → System → Scheduler** page now shows all six recurring jobs (`anidb_sync`, `cleanup`, `scheduler_history_cleanup`, `upgrade_scan`, `wanted_scanner`, `wanted_search`), each with its live state, trigger, and run history. Scheduled work now survives container restarts with its next-fire-time intact, and operators can run-now / pause / resume / edit-trigger / reset every one of them from the UI.
- **Legacy scheduler entry points are now thin adapters** — `start_cleanup_scheduler(app, socketio)`, `start_upgrade_scheduler(app)`, and `WantedScanner.start_scheduler(app, socketio)` no longer spawn their own `threading.Timer` chains. When called by the settings-save path, each function now re-applies the current config interval to the corresponding APScheduler job via `modify_trigger`, so operator edits in the existing settings UI continue to work unchanged.
- **System Tasks page continues to work** — thin proxy objects for `get_cleanup_scheduler()` / `get_upgrade_scheduler()` preserve the `is_executing` / `last_run_at` / `next_run_at` / `_running` surface that `routes/system/tasks.py` reads, so the legacy tasks view is unaffected.

### Tests
- 131 scheduler-related tests green (98 Phase 1–3 + 17 upgrade + 11 anidb + 5 wanted_scanner_split). No regressions.

## [0.57.0-beta] - 2026-04-19

### Added
- **Full scheduler control from the UI** — The action buttons on **Settings → System → Scheduler** are now live. Operators can **Run now** (queues a one-shot execution), **Pause** / **Resume** the recurring job, **Edit trigger** (interval or cron editor with a live "next 3 fires" preview), and **Reset** the trigger back to the code default. Every successful action shows a toast notification.
- **Trigger edit modal** — New modal with two tabs (Interval / Cron). Interval editor accepts seconds/minutes/hours. Cron editor offers three modes: Daily (hour + minute), Weekly (day-of-week chips + hour + minute), and Advanced (raw 5-field cron expression). The next 3 fire times are computed client-side via `cron-parser` and updated as the editor's inputs change.
- **Write endpoints for the scheduler API** — `POST /api/v1/scheduler/jobs/<id>/run-now` (202 on success, 409 if a oneshot is already pending), `POST .../pause`, `POST .../resume`, `PATCH /jobs/<id>` with Pydantic-validated trigger payloads (400 on invalid / unreachable cron), `POST .../reset-default`. Every mutation logs a `scheduler_admin_action` line to the app log with the caller's API-key fingerprint for audit purposes.

### Tests
- +18 new tests across the backend write routes, serializer converter, and frontend `TriggerEditModal` component.
- Playwright E2E spec added for the golden-path user flow (render → run now → toast → edit trigger → edited pill → reset).
- Full scheduler test suite now at 98 tests (80 Phase 2 + 18 Phase 3), all green.

## [0.56.0-beta] - 2026-04-19

### Added
- **Scheduler admin page (read-only)** — New **Settings → System → Scheduler** page lists every registered scheduler job with its live state: current trigger, next fire time, last run status + duration, and a 7-day summary of ok/error/timeout/missed/skipped runs. Action buttons (Run now, Pause, Edit trigger, Reset) are visible but disabled with a "Available in Phase 3" tooltip — the API contract is stable, Phase 3 will unlock the buttons.
- **Per-job run history drawer** — Click **History** on any job card to open a right-side drawer showing the last 50 runs, filterable by status (All / OK / Error / Timeout / Missed / Skipped). Failing rows expand inline to show the captured `error_type` + full `error_msg`.
- **Read-only scheduler API** — Three new endpoints under `/api/v1/scheduler/jobs`: `GET /` (list with live state), `GET /<id>` (single job detail or 404), `GET /<id>/runs` (paginated history with `limit`, `offset`, `status` query params). 503 `SchedulerDownError` is returned when the scheduler is not running on the replica. 10-second server-side cache on the 7-day stats query.

### Tests
- +12 new tests across backend route/serializer suites and the `SchedulerPage` component.
- Full scheduler test suite now at 80 tests (68 Phase 1 + 12 Phase 2), all green.

## [0.55.0-beta] - 2026-04-19

### Added
- **APScheduler-backed scheduler infrastructure** — Introduces a new `SublarrScheduler` service alongside the legacy `threading.Timer` schedulers. Persists jobs to a new `apscheduler_jobs` table backed by `SQLAlchemyJobStore`, so scheduled work survives container restarts with its next-fire-time intact. First shippable phase of the V1 competitive-parity Phase 5 roadmap; user-visible scheduler UI and migration of the 6 Timer sites land in the next rollout phases.
- **Scheduler job run history** — New `scheduler_job_runs` table captures per-execution metadata (started/finished timestamps, duration, status, triggered_by, error type/message). Populated by the tick wrapper on happy path and by event listeners on missed / overlapping fires.
- **Automatic history retention** — New `scheduler_history_cleanup` cron job runs nightly at 03:15 UTC and deletes history rows older than `scheduler_history_retention_days` (default 30, range 1–365).
- **Bounded scheduler shutdown** — On SIGTERM, the scheduler waits up to 25 seconds for in-flight ticks before the container exits, leaving 5 seconds of buffer before Docker's 30-second grace period. Abandoned rows are reconciled to `error/InterruptedByShutdown` on the next startup.
- **Single-instance guard** — New `SUBLARR_SCHEDULER_ROLE` env var (default `primary`) gates scheduler startup. Setting it to `disabled` on additional replicas prevents duplicate firing when horizontally scaling.
- **Prometheus scheduler metrics** — `/api/v1/metrics` now exposes `scheduler_job_runs_total{job_id,status}`, `scheduler_job_duration_seconds{job_id}`, and `scheduler_interrupted_runs_total` for dashboards and alerting.

### Tests
- +68 new scheduler tests across 10 test files covering the facade lifecycle, tick wrapper timeout and error paths, event listeners, migration upgrade/downgrade roundtrip, retention, stale-run reconciliation, run-now one-shot handling, and a full end-to-end bootstrap smoke test.

### Docs
- Phase 5 scheduler-hardening design spec and phase-1 implementation plan added under `docs/superpowers/`.

## [0.54.1-beta] - 2026-04-18

### Changed
- **Massive code-quality refactor (Bucket B)** — 65 structural splits across routes, providers, services, repositories, translator, and frontend styling. Major reductions: `app.py` 739→470 LOC via 4 sibling modules; `translator/core.py` 789→287 LOC via `ass_flow` + `srt_flow`; `search_coordinator.search` method 530→~95 LOC via five in-class helpers; `ProviderBudgetManager` split across three mixin modules (counters / pacing-modes / learning); `WantedRepository`, `TranslationRepository`, `StandaloneScanner`, `WantedScanner` decomposed via mixins; all provider adapters (animetosho, legendasdivx, opensubtitles, sonarr_client) extracted parsing helpers; `routes/webhooks.py` converted to blueprint package. Pure structural refactor — no user-visible behavior changes.
- **Frontend styling migration (A1 pilot)** — Library, Wanted, Queue, and Activity pages migrated from inline styles to Tailwind utilities. Visual appearance unchanged.

### Tests
- Fixed `monkeypatch` target in `test_provider_registry` after `ConfigResolvingMixin` extraction.

## [0.54.0-beta] - 2026-04-18

### Changed
- **Internal: `backend/providers/__init__.py` split across 4 sibling modules** — 893 → 399 LOC (55% reduction). `ProviderManager` now inherits `SearchCoordinatorMixin` + `ConfigResolvingMixin` + `StatusReportingMixin`. Provider-class registration moved to `providers/registry.py`; Flask-context singleton (`get_provider_manager`, `invalidate_manager`) moved to `providers/manager_singleton.py`. Public import surface byte-identical for all 53+ callers. `<500 LOC` regression guard added.
- **Internal: `backend/routes/cleanup.py` split into Flask blueprint package** — 1105 → 43 LOC in `routes/cleanup/__init__.py` (96% reduction). Domain submodules: `dedup`, `orphan`, `rules`, `stats`, `preview`. All 17 URL endpoints under `/api/v1/cleanup` unchanged. `<100 LOC` regression guard added. Shared scan/orphan state preserved at package scope for backwards compatibility with direct attribute access from tests.

### Docs
- **Inspiration Backlog I7** — mixin-to-composition refactor trigger documented in beta-roadmap spec (§4). Fires when any `ProviderManager` mixin grows past ~400 LOC; `SearchCoordinatorMixin` at 878 LOC already meets the threshold but is deferred to a dedicated cycle.
- **New plan documents** — `providers-init-split` (6 tasks) and `routes-cleanup-split` (7 tasks) under `docs/superpowers/plans/`.

### Tests
- **26 new characterization tests + 2 LOC regression guards** pinning the public APIs and file-size invariants of the refactored modules. Providers: 17 tests + `<500 LOC` guard. Cleanup: 7 tests + `<100 LOC` guard. Existing test suites (`test_providers_init.py`, `test_routes_cleanup.py`) unchanged — a deliberate check that the public surface is byte-identical.

## [0.53.2-beta] - 2026-04-18

### Fixed
- **Race in `reload_settings`** — Between lock release and return, a concurrent `reload_settings()` call could cause the first caller to receive the second caller's settings instance. Moved the return statement inside the lock. Pre-existing; no observed prod incident.

### Changed
- **Internal: `backend/config.py` split into four modules** — The 846 LOC god-file was reduced to 36 LOC as a pure re-export façade. View classes, the `Settings` Pydantic model, and the singleton accessors now live in `config_views.py`, `config_settings.py`, and `config_singleton.py` respectively. The public import surface is byte-identical for all 60+ callers. A `<600 LOC` regression guard test prevents silent regrowth.

### Docs
- **Discord and Reddit community links** — Added to README and About page.
- **Beta-roadmap and competitive-parity specs** — Strategic planning documents defining the post-Phase-4a direction (code confidence, observability, UX hardening). See `docs/superpowers/specs/2026-04-18-*.md`.

### Tests
- **Config refactor safety net** — 24 new characterization tests plus a regression guard enforcing `backend/config.py < 600 LOC`.

## [0.53.1-beta] - 2026-04-18

### Fixed
- **Dashboard "Providers: degraded (N/22 active)" count mismatch** — `_health_check_providers` passed `len(provider_statuses)` as the denominator, which counted every registered class (including plugins the user hasn't configured). The status line now filters by the `enabled` flag first, so a fully-configured install reads "healthy (10/10 active)" instead of "degraded (10/22 active)". Three regression tests added.

### Added
- **Multi-key pool UI is now actually reachable** — Phase 4a shipped the `KeysList`/`KeyEditDialog` components but didn't mount them anywhere. A new `ProviderKeysPool` wrapper is mounted in the provider-edit modal (Settings → Providers → edit tile), fetching + mutating via react-query and invalidating the dashboard budget widget on save.
- **Series override UI is now reachable** — `SeriesOverrideSettings` mounted in the series detail page as a settings card. Edits persist via `PATCH /api/v1/series/<id>/settings`; a green toast confirms saves.

### Changed
- **Ruff cleanup** — Auto-fixed 3 check violations (UP017, I001, SIM117) and reformatted 6 legacy files (Phase 1 migration, locustfile, sidecar/post-processor/wanted-search tests). Backend `ruff check .` and `ruff format --check .` are now both clean across the entire codebase.

## [0.53.0-beta] - 2026-04-18

### Fixed
- **Rate-limit errors no longer swallowed by 5 providers** — `animetosho`, `subdl`, `titrari`, `opensubtitles`, and `legendasdivx` catch their own network errors in a broad `except Exception`. The first three were swallowing `ProviderRateLimitError` before it could reach the SearchCoordinator, which meant Phase 3's 429-learning never fired for them (prod showed 299+ swallowed animetosho 429s in 3 hours with zero rows in `provider_learned_limits`). They now re-raise `ProviderRateLimitError` and `ProviderAuthError` before the broad except. A parametrised regression test locks this in.
- **Activity → History tabs remount on filter switch** — Clicking "Löschungen" or "Scans" under Aktivität → Verlauf kept showing the previous filter's rows because `ActivityLogTab` read its initial filter from a prop via `useState(defaultFilter)` which only fires on mount. Adding `key={filter}` to the component forces a remount so every sub-filter switch re-initialises the query correctly.
- **Duplicate scanner no longer hides groups past the first page** — The cleanup UI called `useDuplicates()` with the default `per_page=50` and had no pagination, so a prod library with 263 duplicate groups showed only the first 50 — the remaining 213 were invisible and unclickable. Bumped the default to the backend cap (200) and surface a "X of Y duplicate groups" hint plus a warning label when the list is still truncated.
- **Duplicate scanner warns on cross-episode misfiles** — Groups are detected purely by SHA-256 content hash, which flagged legitimately suspicious cases (e.g. `S01E10` and `S02E10` sharing identical content — a misfiled subtitle, not a safe dedup). The backend now marks such groups with `cross_episode=true`; the UI renders an orange "Cross-Episode" badge with a tooltip so users verify before batch-deleting.

### Added
- **V1 API-Budget Scheduler — Phase 4a: Multi-key pools + per-series overrides** — Each provider can now have multiple API keys organised in a pool. The new `KeySelector` picks the key with the most remaining day-budget per call (budget-aware, with a 60s cache and 429 cooldown). Two new columns on `series_settings` let users override a series's scheduling priority (premium/standard/backlog) and guarantee a minimum number of search attempts per day (hard floor that survives the backlog-reserve gate).
- **`/api/v1/system/budget` exposes per-key breakdown** — Response now includes a `keys: [...]` array with per-key `used / limit / last_429_at / last_used_at`. The outer `tier` is the highest enabled key (vip+ > vip > free); `limits` is the sum across all enabled keys so a second VIP key doubles the aggregate day-budget as expected.
- **`/api/v1/providers/<name>/keys` CRUD endpoints** — List/add/update/delete pool rows with duplicate-label conflict handling. A `POST .../test-connection` fires a cheap provider-specific probe (OpenSubtitles, subdl) with 20/min rate-limit and redacted errors.
- **`PATCH /api/v1/series/<id>/settings` endpoint** — Sets `priority_override` (nullable, one of premium/standard/backlog) and `min_attempts_per_day` (0..50), creating the row if missing.
- **Standalone frontend components** — New `KeysList` + `KeyEditDialog` (settings), new `SeriesOverrideSettings` (library). `BudgetWidget` rows now expand on click to show per-key breakdown when a provider has 2+ keys. All covered by Vitest; DE + EN i18n complete. Components are not yet mounted in ProvidersTab / SeriesDetail — UX integration follows in a subsequent commit.

### Changed
- **Scheduler credential injection moved into the worker thread** — Previously the SearchCoordinator mutated the singleton provider's `api_key` attribute before `executor.submit`, which could race between concurrent `search()` calls. Credentials are now injected inside `_search_provider_with_retry` under a per-provider `RLock`, and restored in a `finally` block.
- **`idx_wanted_sonarr_series` re-added** — Phase 4a's LEFT JOIN on `series_settings.sonarr_series_id` needs the index that was dropped in `h1i2j3k4l5m6` back in April.

### Tests
- **`test_phase4a_e2e.py`** — End-to-end integration: two VIP keys double the aggregate day-budget, `min_attempts_per_day=3` guarantees three oldest-searched items per tick, `priority_override=premium` promotes a backlog item to the first rank.
- **`test_provider_rate_limit_propagation.py`** — Parametrised regression across all 5 paid-credential providers.

## [0.52.0-beta] - 2026-04-17

### Added
- **V1 API-Budget Scheduler — Phase 1: Foundation** — New `ProviderBudgetManager` tracks per-provider API usage across three windows (second / hour / day) with in-memory + optional Redis backing. Providers declare their rate limits and tier metadata; OpenSubtitles auto-detects free/VIP/VIP+ from the API. Failed items no longer freeze permanently — split into `no_result`, `provider_error`, and `no_result_slow` kinds with exponential backoff. Scheduled search supports fair / newest-first / weighted order presets.
- **V1 API-Budget Scheduler — Phase 2: User-Facing** — First-run setup wizard walks new installs through profile selection (light / balanced / aggressive / custom). Dashboard shows a per-provider budget widget with live usage bars and reset countdowns, updated in real time via SocketIO. Stretch mode paces the daily quota evenly across 24h so the whole budget isn't burned in the first hour.
- **V1 API-Budget Scheduler — Phase 3: Intelligence** — The scheduler now learns real provider limits by observing 429 responses: `record_429` reduces a learned adjustment factor (floor 0.1) that multiplies into the effective limit; `tick_recovery` ramps the factor back toward 1.0 after 7 clean days. New pacing modes: **burst** front-loads the quota for the first N UTC hours then paces the remainder; **adaptive** distributes the budget proportional to your observed demand histogram over the last 30 days. Item selection is priority-weighted (premium → standard → backlog); backlog items defer to the next tick when any provider exceeds 50% day-usage. `/api/v1/system/budget` now exposes the learned `adjustment_factor`, `consecutive_good_days`, and `last_429_at` per provider.
- **Dashboard learning badge + pacing-mode selector** — The budget widget renders a `-N%` badge when a provider is currently being throttled by the learned factor. Automation settings expose the stretch / burst / adaptive selector and a burst-window input (1–23 hours).

### Fixed
- **Provider rate-limit recovery no longer over-credits good days** — `ramp_recovery` now guards against rapid consecutive calls so multiple ticks within the same 24h window don't inflate the good-day streak.
- **Budget refunded on submit failure** — When a provider search submission fails before hitting the network, the pre-consumed budget is refunded instead of leaking.
- **`db.wanted` facade forwards priority_weighting** — The module-level facade now passes the new kwarg through so explicit overrides from outside the repo layer work.

### Changed
- **Default `wanted_search_max_items_per_run` bumped from 50 to 500** — The previous default was too low to make progress on larger backlogs under the new budget gating.
- **Scheduler operational failures log at `warning`** — `record_429`, `tick_recovery`, the SearchCoordinator hook, and the backlog-reserve gate now surface their failures at the default log level instead of hiding them in debug.

### Tests
- **`test_phase3_e2e.py`** — End-to-end: a 429 storm reduces the factor, 7 clean days ramp it back up by one step. Verifies Tasks 3–5 integrate correctly on a real DB.
- **Raw-SQL fixture repair** — `test_routes_wanted.py` and `test_routes_wanted_extract.py` now include `priority` and `error_count` in raw INSERTs so the Phase 1 migration's NOT NULL constraints don't trip the 32 helper-based tests.

## [0.51.17-beta] - 2026-04-15

### Fixed
- **Manual "Alte Backups" cleanup rule no longer crashes with a DB type error** — `POST /api/v1/cleanup/rules/<id>/run` on an `old_backups` rule raised `DatatypeMismatch: column "files_deleted" is of type integer but expression is of type text[]`. `cleanup_old_backups` returns `{"deleted": [list of paths]}`, but `services/cleanup_rule_runner.execute_rule` passed that list straight into `repo.log_cleanup(files_deleted=...)` where the column is an integer count. The scheduler path in `cleanup_scheduler._execute_cleanup` already converted the list to a count; the manual endpoint did not. Convert via `len(...)` so the manual run reaches the same result path. `bytes_freed` is explicitly 0 because `cleanup_old_backups` does not track file sizes.

## [0.51.16-beta] - 2026-04-15

### Fixed
- **Pin setuptools below 81 to preserve `pkg_resources`** — `0.51.15-beta` pinned `setuptools>=70` to bring back `pkg_resources` for `ffsubsync`/`webrtcvad`, but pip resolved to `setuptools 82` which dropped the `pkg_resources` shim entirely (deprecated since 67.5, removed in 81). Tightened the pin to `setuptools>=70,<81` so `pkg_resources` remains importable.

## [0.51.15-beta] - 2026-04-15

### Fixed
- **Auto-sync no longer crashes on videos without embedded subtitle streams** — `ffsubsync` falls back to `webrtcvad` for voice-activity detection when the reference video has no subtitle track to align against, and `webrtcvad` imports the deprecated `pkg_resources` shim. Python 3.12 base images stopped shipping `setuptools` by default, so the import raised `ModuleNotFoundError: No module named 'pkg_resources'` and the sync job failed. The earlier `0.51.12-beta` smoke test on Rent-a-Girlfriend S05E02 happened to use a video with embedded subtitles and skipped this codepath, masking the bug. Pin `setuptools>=70` in `requirements.txt` so `pkg_resources` is always available.

## [0.51.14-beta] - 2026-04-15

### Fixed
- **Auto-sync, NFO export, and pipeline result now point at the actual saved file** — The wanted-search runner spammed `Auto-sync skipped: subtitle path does not exist on disk` for FateZero, FateApocrypha, To Your Eternity, Zombie Land Saga, and To LOVE-Ru after `0.51.12-beta` started exposing pipeline path mismatches. Root cause: `providers.download_manager.save_subtitle` silently rewrites the file extension when the actual subtitle format does not match the input extension (e.g. caller asked for `.de.ass` but content detection found SRT) and returns the corrected path. Six of seven callers ignored the return value and continued using the stale original path for downstream operations. Capture the returned path at all seven callsites in `wanted_search/process.py`, `wanted_search/post_processor.py`, and `translator/providers.py`. `download_manager.save_subtitle` also now logs a `WARNING` whenever it rewrites an extension so the production frequency is observable.

### Tests
- **Regression coverage for the save_subtitle return-path contract** — New `TestSaveSubtitleReturnPathPropagated` simulates a provider that says ASS but delivers content saved as SRT and asserts the rewritten path reaches `_try_auto_sync` and the response dict. Three existing `TestTryAutoSync` cases now use real `tmp_path` files so they are not silently masked by the `0.51.13-beta` `os.path.isfile` guard.

### Docs
- **Long-term API redesign proposal** — `docs/refactor-proposals/save-subtitle-api-v2.md` describes a keyword-only `dest_dir` / `base_name` signature plus a `SavedSubtitle` dataclass return so the discard-the-return-value misuse pattern becomes structurally impossible.

## [0.51.13-beta] - 2026-04-15

### Fixed
- **Auto-sync skipped cleanly when sidecar is missing** — After shipping `ffsubsync` in `0.51.12-beta`, the wanted-search runner spammed `Auto-sync failed: [Errno 2] No such file or directory` right after startup. Root cause: the post-download pipeline sometimes passes a subtitle path whose file is not on disk (e.g. the pipeline claims a `.de.ass` while only `.de.srt` exists). Previously masked by `SyncUnavailableError` when ffsubsync was absent. `_try_auto_sync` now checks both `subtitle_path` and `video_path` with `os.path.isfile` and logs a `WARNING` (`Auto-sync skipped: ... does not exist`) instead of raising from `shutil.copy2`.

## [0.51.12-beta] - 2026-04-15

### Fixed
- **Auto-sync now actually runs** — `ffsubsync` is bundled into the Docker image. Previously every webhook-triggered download logged `Auto-sync skipped: ffsubsync is not installed` and passed through unaligned; post-processing now aligns downloaded `.de.ass` / `.en.ass` files to the video timeline.

## [0.51.11-beta] - 2026-04-14

### Added
- **Post-extract sidecar cleanup by language profile** — After the batch-probe pipeline extracts subtitles + remuxes the container, it now compares every sidecar file on disk against the item's language profile (`target_languages` plus `source_language` when `wanted_auto_translate` is on). Anything outside that set (e.g. `.jpn.ass` when the profile targets `de` + `en`) is moved into the same trash folder used by the remux backup, not hard-deleted. Unknown / `und` language tags are preserved to avoid destroying data that cannot be classified. Language normalisation via new `normalize_language_code` reverse lookup handles `ger`/`deu`/`german`→`de`, `eng`→`en`, `jpn`→`ja`, etc.
- **Retroactive cleanup endpoint** — New `POST /api/v1/cleanup/non-target-subs` walks the configured `media_path`, unions every profile's `target_languages`, and moves legacy non-target sidecars to trash. Defaults to `{"dry_run": true}` which only counts and samples; actual move requires explicit `{"dry_run": false}`. Aborts when no target languages are configured so an empty profile list can never wipe the whole library.

### Fixed
- **`process_wanted_item` no longer overwrites extracted sidecars** — When the target-language `.ass` (or `.srt` with `upgrade_enabled=false`) already exists next to the video the provider search is skipped, the wanted item is marked `extracted`, and the pipeline returns `status=skipped` with a human-readable reason. Previously Step 1 of the search could save a provider version over a freshly extracted sidecar because the `is_upgrade` gate did not apply to non-upgrade items. SRT satisfaction with `upgrade_enabled=true` still falls through so the SRT→ASS upgrade path keeps working.

## [0.51.10-beta] - 2026-04-14

### Fixed
- **Webhook pipeline now has Flask app context** — The `_webhook_auto_pipeline` thread touches the DB (`get_wanted_items_by_path`, `process_wanted_item`) which requires a Flask-SQLAlchemy app context. The raw `threading.Thread` used so far had none, so every DB call raised `Working outside of application context` and the entire auto-download path failed silently — caught by the outer `try/except` that logged only a bland `search/process failed` warning. A new `_spawn_pipeline()` helper captures `current_app` from the request handler and pushes `app_context()` inside the worker thread; the Sonarr, Radarr, and Jellyfin PlaybackStart handlers all route through it now. This is a pre-existing bug that 0.51.9 surfaced by always calling `process_wanted_item` for every language.

## [0.51.9-beta] - 2026-04-14

### Added
- **Webhook pipeline downloads without translate + iterates all languages** — Previously the Sonarr/Radarr webhook auto-pipeline only downloaded subtitles when `webhook_auto_translate=true` (via `process_wanted_item`) and fell back to search-only when translation was off, which meant users with the common "download yes, Ollama-translate no" config got search results but no files. And `get_wanted_item_by_path` returned a single item per path, so multi-target-language setups (e.g. `de` + `en`) only processed the first language. The pipeline now looks up all wanted items for the imported path via new `get_wanted_items_by_path` and runs `process_wanted_item` on each one, independent of the translation setting. `process_wanted_item` already respects `wanted_auto_translate` internally, so disabled translation continues to skip Steps 2/4/5 (source-lang + translate) while Steps 1+3 (direct target-lang ASS/SRT download) still run. A failure on one language no longer short-circuits the others.

## [0.51.8-beta] - 2026-04-14

### Fixed
- **Index-cleanup migration now completes on Postgres** — The `h1i2j3k4l5m6` migration used `DROP INDEX CONCURRENTLY` inside an `autocommit_block`, which collided with Alembic's default transactional DDL assumption and rolled the entire migration back silently. Switched to plain `DROP INDEX IF EXISTS` inside the normal migration transaction — all target indexes are under 1 MB, so the brief `AccessExclusiveLock` is measured in milliseconds and the cleanup now lands cleanly.
- **Alembic auto-upgrade errors are no longer silent** — The non-fatal wrapper in `app.py` caught every exception but logged only `str(e)`, which is empty for some exception types. That hid the silent migration failure for weeks. Added `exc_info=True` so future migration failures land in the log with the full traceback.

## [0.51.7-beta] - 2026-04-14

### Fixed
- **Alembic chain unstuck** — Migration `g1h2i3j4k5l6_add_subtitle_downloads_indexes` has been silently failing on every prod startup with `relation "idx_subtitle_downloads_downloaded_at" already exists`, because SQLAlchemy `create_all()` already creates that index from the model definition. The non-fatal wrapper swallowed the error but pinned `alembic_version` one step behind the real head, so every later migration (including the 0.51.6 index cleanup) was blocked for weeks without anyone noticing. Rewrote both `CREATE INDEX` calls as raw SQL with `IF NOT EXISTS` so the migration tolerates a pre-existing state and the chain can reach HEAD. This release unblocks the dead-index cleanup from 0.51.6.

## [0.51.6-beta] - 2026-04-14

### Fixed
- **WantedScanner timer leak on settings save** — Every config-UI save was leaking a pair of `threading.Timer` instances because `start_scheduler()` overwrote the timer references without cancelling the previous ones. The old chains kept ticking and produced `Wanted scan already running, skipping` log lines when they eventually fired. `start_scheduler` now cancels the previous timer pair first, and the `_schedule_next_*` helpers also cancel before swapping, so recursive rescheduling stays single-chain.

### Changed
- **Removed 6 unused database indexes** — After two weeks of prod runtime `pg_stat_user_indexes` reported zero scans on six indexes. New migration `h1i2j3k4l5m6` drops them with `DROP INDEX CONCURRENTLY` on PostgreSQL (no write blocking). Removed: `subtitle_hashes.idx_subtitle_hashes_file_path` (100% duplicate of the UNIQUE constraint on the same column), `activity_log.idx_activity_log_event_type`, `activity_log.idx_activity_log_created_at`, `wanted_items.idx_wanted_sonarr_series`, `wanted_items.idx_wanted_radarr_movie`, `subtitle_downloads.idx_subtitle_downloads_path`. Frees ~2 MB of storage and saves index-maintenance cost on every insert/update. `idx_wanted_sonarr_episode` and the trigram GIN indexes on `search_*` tables are kept for existing query paths even though they are currently idle.

## [0.51.5-beta] - 2026-04-14

### Fixed
- **Stream removal after extraction now works end-to-end** — The mkvmerge `--subtitle-tracks` exclusion argument was built as `!3,!4`, which mkvmerge v91+ rejects as an invalid BCP 47 language tag. The correct form is `!3,4` (single `!` at the start of the list). Every subtitle extraction in production was logging `mkvmerge failed (exit 2)` with an empty reason — subtitles were extracted correctly to `.ass` files but the tracks stayed in the container. Error capture now also falls back to stdout when stderr is empty, because mkvmerge writes hard errors to stdout.
- **Circuit breaker hardening** — Auth and rate-limit errors in provider search methods were caught by generic exception handlers and returned as empty results, preventing the circuit breaker from ever opening. All three layers (download, provider search, coordinator retry loop) now correctly propagate these errors.
- **Orphan scanner false positives** — Episode titles containing dots (e.g. `Mr. Saturday`) were truncated by the language-tag regex, producing false orphan reports. The regex is now anchored to known subtitle extensions (srt/ass/ssa) and accepts modifier suffixes.
- **Wanted-search NULL guard** — `process_wanted_item` no longer crashes with a TypeError when `search_count` is NULL. Items inserted before a later default=0 migration triggered this crash, which in turn caused retry storms that logged identical tracebacks thousands of times at the same millisecond.
- **Unknown API paths return JSON 404** — `/api/v1/*` paths that do not match a registered blueprint now return a proper 404 instead of falling through to the SPA with HTTP 200. Client bugs fail loudly instead of silently.
- **Logging setup is idempotent** — Repeat `create_app()` invocations (tests, reloaders) no longer leak RotatingFileHandler and SocketIOLogHandler instances. Previously each leak multiplied every log record N-fold, producing the same entry at the same millisecond in the log file.
- **Sonarr/Radarr error loop on unconfigured setups** — Instance lists with empty `url` or `api_key` are now dropped at the factory. Previously a client was constructed with empty strings and every scan tick ERROR-logged `Sonarr GET /series failed after 3 attempts`.

### Docs
- **Security reporting** — SECURITY.md now points exclusively to GitHub security advisories; removed the redundant email path.

## [0.51.4-beta] - 2026-04-13

### Fixed
- **Provider errors now fully propagate to circuit breaker** — Auth and rate-limit errors in provider search methods were caught by generic exception handlers and returned as empty results, preventing the circuit breaker from ever opening. All three layers (download, provider search, coordinator retry loop) now correctly propagate these errors.
- **Server rate-limit tracking across threads** — When one search thread receives a 429 from a provider, a shared timestamp is set so all other concurrent threads skip that provider immediately instead of each hitting the same rate limit independently.
- **Timeouts propagated as errors** — Provider timeouts were silently returned as empty results. They now raise ProviderTimeoutError so the circuit breaker counts them as failures.

### Changed
- **Database indexes for subtitle_downloads** — Added indexes on `downloaded_at` and `file_path` columns, eliminating sequential scans on the 7.7M-row table. Batch worker count reduced from 4 to 2 to prevent CPU overload on small containers. Circuit breaker cooldown increased from 60s to 300s.

## [0.51.3-beta] - 2026-04-13

### Fixed
- **Subtitle hash UniqueViolation on concurrent writes** — Replaced check-then-insert with atomic UPSERT (INSERT ... ON CONFLICT DO UPDATE) for the subtitle_hashes table, preventing PendingRollbackError cascades during parallel wanted searches. Includes explicit session rollback in all callers.
- **Circuit breaker not wired into download path** — download_subtitle() now checks allow_request() before each download and records success/failure on the circuit breaker. Applies to all 22+ providers. OpenSubtitles HTTP 406 (quota exhausted) is now raised as ProviderRateLimitError with reset time instead of a generic error.
- **Log viewer entries overlapping** — Replaced fixed 30px row height with dynamic measurement via measureElement, preventing multi-line tracebacks from rendering on top of each other.
- **Status bar missing batch and provider status** — Footer now shows batch extraction/search activity and a throttled provider count with names on hover.

### Tests
- Added 20 integration tests for atomic UPSERT behavior, batch extraction flows, and download manager rollback handling.
- Added 2 StatusBar tests for throttled provider indicator.

## [0.51.2-beta] - 2026-04-12

### Fixed
- **Firefox subtitle rendering** — libass-wasm createTrack crashes in Firefox (ass_read_file returns NULL). Added WebVTT fallback: Firefox now uses native `<track>` elements with ASS→VTT conversion. Chrome/Edge/Safari keep full ASS rendering via SubtitleOctopus.
- **OpenAPI security declarations** — All 286 API routes now have explicit security declarations in the OpenAPI spec. Previously 165 routes appeared public in the spec despite being protected by runtime auth hooks.

### Docs
- **SECURITY.md** — New security policy documenting threat model, 3 pentest rounds (25 findings, all CRITICAL/HIGH resolved), accepted risks, and production security checklist.
- **MIGRATION.md** — New upgrade guide covering beta-to-V1 migration path with version-specific breaking changes and troubleshooting.

### Tests
- **737 new backend tests** — 27 new test files covering routes (standalone, notifications, whisper, webhooks, subtitle processor), services (wanted scanner, video player, cleanup, marketplace, standalone manager, NFO parser, file watcher), translator package (core, manager, jobs, helpers, cache), translation backends (DeepL, Google, LibreTranslate, Ollama, OpenAI), and DB repositories (standalone, hooks, jobs, library, whisper). Added Locust load testing configuration.

## [0.51.1-beta] - 2026-04-12

### Fixed
- **Graceful shutdown** — Background threads (wanted scanner, upgrade scheduler) now stop cleanly on SIGTERM instead of blocking container shutdown for up to 60 seconds.

### Tests
- **Full module coverage achieved** — Added 1,290 new tests across 10 files covering all previously untested modules: forced detection, mediainfo utils, download manager, HTTP session, spell checker, OCR service, retranslation, audio visualizer, OpenAPI spec, translation repository, track routes, and standalone scanner. Backend test suite now at 2,793 passing tests with 100% module coverage.

## [0.51.0-beta] - 2026-04-12

### Added
- **Provider transparency** — The dashboard provider widget now shows real-time status badges: throttled providers display a countdown timer, circuit-breaker-open and auto-disabled providers show their state clearly, and problems sort to the top. The activity queue displays a provider status line during searches (e.g. "5 active · 3 throttled") so users understand why searches are slow instead of seeing a frozen progress bar.

### Fixed
- **Cleanup stats crash** — The cleanup statistics endpoint threw a KeyError because `get_duplicate_groups()` returns `file_size` but `get_disk_stats()` accessed `size`. The key name mismatch caused every `/api/v1/cleanup/stats` request to fail with HTTP 500.

## [0.50.1-beta] - 2026-04-12

### Changed
- **V1 code health: split 10 oversized backend files** — All files exceeding the 800-line project limit have been refactored into focused modules: wanted_scanner_core (1233→627), cleanup routes (1113→928), standalone routes (967→786), profiles routes (964→748), bazarr_migrator (948→576), translator core (926→789), providers init (847→797), subtitles routes (824→785), and api_keys routes (803→796). config.py (812) accepted as declarative exception.
- **Removed 86 completed beta planning documents** — All plan/spec/research/summary files from v0.23–v0.50 deleted; replaced by a single Road to V1 release roadmap spec.

### Fixed
- **6 broken tests repaired** — Remux duration mismatch test updated for widened tolerance (v0.47.7), wanted search dedup collision fixed, CleanupSettings tests aligned with v0.47.3 redesign, SubtitlePresencePills test updated for v0.49.0 pill removal.

## [0.50.0-beta] - 2026-04-11

### Added
- **Settings search (Ctrl+K)** — Spotlight-style modal lets users search all settings pages and individual fields by name or description. Selecting a result navigates to the correct page and highlights the matched field with a 5-second pulsing glow.

### Fixed
- **Duplicate groups crash** — Backend returned `hash`/`path`/`size` keys instead of `content_hash`/`file_path`/`file_size`; the Cleanup page now loads without a TypeError.
- **Settings highlight not firing** — Fixed field matching via `htmlFor` normalisation and a custom-event mechanism for same-page navigation. Added missing `htmlFor` attributes to all Toggle-based FormGroups so every searchable field can be highlighted.
- **Highlight animation invisible** — Replaced broken CSS `@keyframes` (silently ignored by the browser) with JS-driven inline-style transitions, giving a reliable 5-second pulse sequence.

## [0.49.0-beta] - 2026-04-11

### Added
- **Wanted list visual redesign** — Multi-language groups now have a purple left accent border and a darker header row to clearly separate groups. Language tag suffixes (e.g. `[EN]`, `[DE]`) are stripped from titles since the language badge on each sub-row already conveys that information. A status legend showing all six possible states is displayed above the table.

### Fixed
- **"No embedded subtitles" pill hidden when empty** — The "nicht eingebettet" pill and its separator are no longer shown when a video file has no embedded subtitle tracks, reducing visual noise in the Existing column.

## [0.48.0-beta] - 2026-04-11

### Added
- **Wanted: grouped episode rows** — Episodes with multiple target languages now appear as a single row with one language sub-row per language, instead of a separate row for each. The title, S/E number, and "Added" date render once per episode group; the language badge, status, subtitle presence, search count, last-search time, and action buttons appear per language sub-row. Supports any number of target languages (DE + EN + JP etc.).

### Fixed
- **Wanted: search results panel restored** — Clicking a row in the Wanted list now correctly opens the inline search-results expansion panel for that item. The panel was previously disconnected and could never be shown.

## [0.47.7-beta] - 2026-04-11

### Fixed
- **Auto-extract reliability** — Four recurring failures in the embedded subtitle extraction pipeline have been resolved: (1) Duration mismatch false-positives on MKVs with phantom trailing segments are fixed by widening the remux tolerance from ±2 s to max(5 s, 1 % of file duration). (2) Non-UTF-8 bytes in file paths or ffmpeg stderr no longer crash extraction — all subprocess calls now use `errors="replace"`. (3) Race condition where two workers processed the same file concurrently now produces a clear log message instead of a cryptic "expected -1, got 0" error. (4) Default ffmpeg timeout for subtitle extraction raised from 120 s to 300 s, preventing spurious timeouts on large files over NFS.

## [0.47.6-beta] - 2026-04-11

### Fixed
- **Dashboard stats PostgreSQL error** — Fixed a type mismatch where the `upgrade_candidate` column (integer) was compared to a boolean `True`, causing PostgreSQL to throw "operator does not exist: integer = boolean" on every dashboard load. Query now uses `== 1` to match the integer column type.

## [0.47.5-beta] - 2026-04-10

### Fixed
- **Auto-extract item_id is None in batch scan** — When the wanted scanner runs in batch mode, `_commit()` is a no-op and SQLAlchemy never assigns the autoincrement PK until an explicit flush. Added `session.flush()` after `session.add()` so `item.id` is populated before being returned, eliminating the "Wanted item None not found" errors and cascading logging crashes during startup scans.

## [0.47.4-beta] - 2026-04-10

### Fixed
- **Wanted search crashes on startup** — ThreadPoolExecutor worker threads now each receive their own Flask application context. Previously every parallel item search raised "Working outside of application context", causing the startup search to fail for all items silently.
- **Language profiles blocked by duplicate Alembic revision** — A duplicate revision ID (b2c3d4e5f6a7) caused all pending migrations to be skipped on production, which prevented creation of language profiles. The hi_preference migration was renumbered, a merge migration added, and the chain restored.

## [0.47.3-beta] - 2026-04-10

### Changed
- **Cleanup page completely overhauled** — Instead of a rule manager with sidebar, modal, and arbitrarily named rules, there are now 5 fixed operations (Language Filter, Format Upgrade, Orphaned Files, Orphaned DB Entries, Old Backups) as collapsible cards with toggle, inline configuration, and schedule. No more "Create new rule" required.

### Fixed
- **Preview now shows concrete file examples** — The dry run returns up to 20 example files with path, size, and deletion reason (e.g. `lang:ja`), instead of just counts.
- **Cleanup UI fixes** — Fixed dropdown clipping in the language filter, disk widget more compact, layout and save feedback reworked.

## [0.47.2-beta] - 2026-04-10

### Fixed
- **FormGroup dividers in light mode** — The dividers between settings fields used a hardcoded dark color (`rgba(42,46,56,0.5)`) instead of `var(--border)` and were incorrectly colored in light mode.
- **Wanted page: double scrollbar** — `height: calc(100vh - 40px)` ignored the main padding (24 + 60 px), which pushed the table 44 px past the visible area. Corrected to `calc(100vh - 108px)`.
- **Settings nav: insufficient top spacing** — The sticky sidebar started with only 4 px spacing from the top edge. Increased to 16 px.
- **PillTabs: invisible in light mode** — The tab container had no border and visually blended with the page background; border `var(--border)` added.
- **CleanupTab: section content without indentation** — The content of collapsible sections had no `pt-3`, causing it to start directly below the toggle button. Top padding added.
- **Logs page: inconsistent page header** — Raw `<h1>` heading replaced by the canonical `PageHeader` component; height calculation adjusted from `7rem` to `8rem`.

## [0.47.1-beta] - 2026-04-10

### Fixed
- **Wanted scheduler logging** — `scan_all()` now correctly logs `EVENT_SCAN` (was silent before); `search_all()` logs `EVENT_SEARCH` instead of `EVENT_SCAN`, preventing search results from appearing as scan entries in the activity log. Search now also runs on startup by default.
- **Dashboard provider health** — Provider success rate was treated as a 0–100 integer but the API returns a 0–1 decimal; dots and percentages now display correctly.
- **Trash page** — Complete redesign: stats bar with total sizes and retention info, expiry badges color-coded by urgency, delete button for MKV backups, all strings via i18n.
- **Settings navigation** — Removed the tile overview page; settings now open directly on General.
- **Cleanup rules** — Fixed 5 API contract mismatches: `getCleanupRules` now handles `{rules:[…]}` wrapper; `deleteDuplicates` sends correct key `groups`; history normalizes `items→entries`; preview sends `{action:"dedup"}` with correct response mapping; scan status normalizes `running:bool→status:string`. The `old_backups` manual run now actually deletes files instead of just listing them.
- **Cleanup modal** — Redesigned rule-creation dialog with icon button cards, backdrop-close, Enter-to-submit, and X close button.

## [0.47.0-beta] - 2026-04-09

### Added
- **Movie Subtitle Management** — Existing subtitle sidecar files are now displayed on the Movie detail page with a full actions menu (HI removal, common fixes, timing offset).
- **Timing Offset Tool** — The subtitle actions menu now includes a "Shift Timing" option that applies a millisecond offset to any sidecar subtitle file directly from the UI.
- **Forced Scoring per Language Profile** — Language profiles can now specify include / prefer / exclude / only for forced subtitles, wiring directly into the scoring pipeline.
- **Cutoff Language in Profile Editor** — Language profiles now expose the cutoff_language field, allowing per-profile cutoff configuration.
- **74 Language Options** — The language selector was expanded from 20 to 74 supported languages.
- **HI Preference in Profiles** — Language profiles now carry a hearing-impaired preference (prefer / avoid / only) that feeds directly into subtitle scoring.

### Fixed
- **Toggle Revert Bug** — Settings toggles (AniDB, Standalone, Remux) were reverting to OFF immediately after click because of a `=== 'true'` string comparison against boolean values returned by the backend. All affected tabs now use `boolVal()`.
- **Optimistic Toggle Updates** — Config toggles now update the cache immediately on click, so the UI feels instant instead of waiting for the GET refetch.
- **HI/Forced Preference Migration** — Source/target language and HI/forced preference settings were moved from the General page to the Subtitles page where they belong.
- **Advanced Settings Label** — The collapsible advanced section now shows "Advanced Settings" instead of "0 advanced settings" when no count is provided.
- **German locale encoding** — 90 broken UTF-8 sequences (Ã¤, Ãœ, ÃŸ, etc.) in de/common.json were corrected to proper umlauts (ä, Ü, ß, …).

### Changed
- **Settings Information Architecture** — Settings fields were consolidated into their correct sub-pages (ffmpeg_timeout moved to Automation → Search & Scan; format tools section removed).
- **Language Profile Editor** — Translation fields removed from the profile editor; language options deduplicated and expanded.

## [0.46.0-beta] - 2026-04-06

### Added
- **Persistent settings navigation** — All settings pages now have a permanent sidebar navigation (SettingsNav + SettingsShell) that remains visible on every sub-page.

### Fixed
- **Language profiles prominently placed** — Language Profiles are now the first section on the Subtitles page and are immediately visible instead of deeply hidden in a collapsed area.
- **Language profile form fully localized** — All UI strings in the Language Profiles form are now properly translated for both supported languages (Save, Cancel, Target Languages, Profile Name, etc.).
- **Batch-Extract no longer removes subtitles without sidecar** — If extraction produces an empty sidecar file, the embedded subtitle stream is not removed from the MKV. Prevents data loss on failed extraction.

## [0.45.0-beta] - 2026-04-06

### Added
- **Settings redesign — advanced fields system** — FormGroup now supports
  an `advanced` prop that renders an amber "Advanced" badge and tooltip
  instead of an inline hint, reducing visual clutter for power-user options.
  SettingsSection displays a collapsible "N advanced settings" toggle
  when advanced fields are present.
- **LanguagePillSelector component** — Multi-language selection in Language
  Profiles now uses interactive pills with a dropdown, replacing free-text
  comma-separated input. Includes full LANGUAGE_OPTIONS list (20 languages).
- **Dedicated settings sub-pages** — Five settings areas extracted into their
  own routes for cleaner navigation: Post-Processing (`/automation/post-processing`),
  Hooks & Webhooks (`/system/hooks`), Metadata/AniDB (`/connections/metadata`),
  Stream Management/Remux (`/subtitles/stream-management`), and Transcription/Whisper
  (`/providers/transcription`). Old `/settings/hooks` and `/settings/webhooks`
  routes redirect automatically.
- **Settings i18n — hint text and advanced keys** — All settings fields now
  have translated hint/description text. Advanced toggle labels and section
  titles are fully localised in EN and DE.

### Fixed
- **Unused import removed** — Stale `Workflow` import cleaned up from
  AutomationSettings after the Post-Processing extraction.

## [0.44.0-beta] - 2026-04-06

### Added
- **Unified History Tab** — History and activity log merged into a single tab. Sub-filters (Downloads / Extractions / Deletions / Scans) switch between views.
- **Readable subtitle pills in the Wanted section** — Pills now show clear text (e.g. "DE missing", "DE ASS ⬇") instead of cryptic symbols, with explanatory tooltips on hover.

### Fixed
- **Duplicate presets button** — The preset button was rendered twice in the Wanted filter area; one was removed.
- **Filter dropdown transparent** — Popover for "Add filter" and "Presets" had no visible background and did not close when clicking outside; both fixed.
- **Filter field names** — Field labels in the filter dropdown (Status, Type, Subtitle Type, Title) are now correctly translated.
- **Activity tab i18n** — Duplicate JSON key `history` in activity.json was overwriting the filter labels; merged. Second filter bar in ActivityLogTab suppressed when used from UnifiedHistoryTab.
- **Wanted page subtitle** — Page description is now correctly localized via i18n.

## [0.43.0-beta] - 2026-04-06

### Added
- **Full UI localization (i18n)** — All visible strings in the interface have been migrated to the react-i18next system. The language can now be switched between German and English via settings. Covers all pages (Library, Wanted, History, Logs, Plugins, Setup, Settings) and components (BatchActionBar, SpellCheckPanel, SubtitleEditor, Charts, Standalone mode status, Cleanup rules, and many more).

## [0.42.0-beta] - 2026-04-06

### Added
- **Update indicator** — Pulsing amber dot on the Settings icon and a chip (↑ vX.Y.Z) next to the version number in the sidebar when a newer release is available on GitHub. The version number in the StatusBar becomes clickable and opens a popover with a link to GitHub Releases.
- **Logs page** — New route `/logs` with its own sidebar icon (ScrollText) for direct access to backend logs.
- **Full i18n localization** — All Settings pages (General, Automation, Scoring, Backup, AniDB, Cache), the Trash page, and other UI pages (Library, Plugins, Setup, Statistics, etc.) are now fully translatable. Fallback language is German.

## [0.41.8-beta] - 2026-04-05

### Fixed
- **Wanted items removed after download** — Wanted items are now deleted from the database immediately after a subtitle is successfully downloaded (previously they accumulated with `status = "found"` and were never removed). 71 stale entries cleaned up on deploy. The scanner will not re-add items that already have a subtitle file on disk.
- **Dashboard metrics populated** — The total subtitles, average score, and low score stats showed `—` because the `/stats` endpoint never returned these values. Now returns `total_subtitles` (count from `subtitle_downloads`), `average_score` (avg score), and `low_score_count` (upgrade candidates).
- **Activity page: Download history restored** — The `Downloads` tab was showing the empty `ActivityLogTab` (new `activity_log` table) instead of `HistoryPage` (subtitle_downloads). Restored correctly; the `ActivityLogTab` is now its own separate `Activity Log` tab.

## [0.41.6-beta] - 2026-04-05

### Fixed
- **Alembic duplicate revision** — `make_glossary_series_id_nullable` and `add_activity_log` both carried revision ID `e4f5a6b7c8d9`. Renamed `make_glossary_series_id_nullable` to `f2a3b4c5d6e7` and updated the four dependent migrations (`add_fansub_preferences`, `add_chapter_cache`, `add_glossary_metadata`, `add_datetime_to_health_results`). Container startup no longer fails with "Revision is present more than once".

## [0.41.0-beta] - 2026-04-04

### Added
- **Cleanup Rules page** — Dedicated first-class Settings page (`/settings/cleanup`) replacing the old CleanupTab. Rule list sidebar + detail view with 4 rule types: Language Filter (delete sidecars in non-allowed languages), Format Upgrade (delete SRT when ASS exists), Orphan Files (delete subtitle sidecars with no matching video), and DB Cleanup (remove DB entries whose subtitle file no longer exists on disk). Each rule has a name, enabled toggle, and schedule (manual / daily / weekly / after scan). Dry-run preview before executing. `.nfo` files are never touched.
- **`schedule` column on `cleanup_rules`** — New `schedule` column (manual/daily/weekly/after_scan) added via Alembic migration `f0e1d2c3b4a5`; existing rules default to `manual`.
- **Rule executors** — `backend/services/cleanup_executors.py` with pure executor functions for all 4 rule types, supporting `dry_run` mode for preview.
- **`POST /api/v1/cleanup/rules/{id}/preview`** — New dry-run endpoint returning files that would be deleted with estimated MB freed.

## [0.40.0-beta] - 2026-04-04

### Added
- **Subtitle Presence Pills** — The `Vorhanden` column on the Wanted page is replaced by a pill-based `Untertitel` column. A left pill shows the target-language subtitle status (`DE ✗` / `DE SRT ↑` / `DE ↓ ASS`); a right group shows all other embedded subtitle streams in the video file (`EN ↓ ASS`, `+N ▾` overflow dropdown sorted by configured source language). The `↑` upgrade arrow only appears when the upgrade candidate flag is set.
- **`embedded_languages` field** — New `embedded_languages` TEXT column on `wanted_items` (Alembic migration `c6d7e8f9a0b1`). The wanted scanner now probes and stores all non-target embedded subtitle streams at both movie and episode scan sites.
- **`get_all_subtitle_streams()`** — New utility in `ass_utils.py` returning all embedded subtitle streams as `[{lang, format}]`, with optional target-language exclusion and deduplication.

### Changed
- **Wanted column renamed** — i18n key `existing_col` changed from `"Vorhanden"` to `"Untertitel"` (DE) and `"Existing"` to `"Subtitles"` (EN).
- **`upsert_wanted_item` partial-update safety** — `embedded_languages` is no longer overwritten to `[]` by call sites that do not supply the field (episodes route, standalone scanner); existing data is preserved on partial updates.

## [0.39.0-beta] - 2026-04-03

### Added
- **Post-Processing UI** — Toggle and command textarea for `post_processing_enabled` / `post_download_command` added to Settings → Automation → Processing Pipeline; 7 substitution variables supported (`{subtitle_path}`, `{language}`, `{provider}`, `{score}`, `{media_type}`, etc.)
- **Rate limiting on critical routes** — `POST /api/v1/config/import` (5/min), `GET /api/v1/config/export` (30/min), `POST /api/v1/auth/setup` (5/min), `POST /api/v1/auth/change-password` (5/min + 20/hr), `POST /api/v1/providers/search` (20/min)
- **Provider cache metrics** — `sublarr_provider_cache_hits_total` and `sublarr_provider_cache_misses_total` Prometheus counters with `layer=fast/db` label; now increment correctly from two-tier cache path
- **DB performance indexes** — Composite index `(status, retry_after)` on `wanted_items` for scan-loop filter; `language` index on `subtitle_downloads` for provider history queries (Alembic migration `b5c6d7e8f9a0`)
- **Configurable Gestdown retry delay** — `gestdown_retry_delay_s` config field (default `1.0`, env `SUBLARR_GESTDOWN_RETRY_DELAY_S`); replaces hardcoded `time.sleep(1)` on HTTP 423; set to `0` to disable for batch scans
- **OpenAPI docstrings** — All 6 endpoints in `routes/auth_ui.py` and `stream_media()` in `routes/media.py` now have full OpenAPI YAML docstrings with status codes and schemas

### Changed
- **`providers/__init__.py` refactored** — 1404 → 843 LOC; search coordination extracted to `providers/search_coordinator.py` (`SearchCoordinatorMixin`)
- **`wanted_search/process.py` refactored** — 1067 → 695 LOC; post-download logic extracted to `wanted_search/post_processor.py`; score selection to `wanted_search/score_selector.py`
- **Frontend splits** — `ConnectionsSettings.tsx` (938 → 43 LOC), `EventsTab.tsx` (903 → 12 LOC), `api/system.ts` (888 → 20 LOC); all split into domain sub-components with barrel re-exports

### Tests
- **+58 new backend tests** — Route tests for `config`, `mediaservers`, `media`, `blacklist`, `series_audio`; unit tests for `archive_utils` (ZIP bomb/slip) and `anidb_sync` (token parser, XML processor, 409 guard)
- **+6 frontend tests** — `Library.test.tsx` (series/movies tab, view toggle) and `SeriesDetail.test.tsx` (title, season, episode render)
- **`test_security.py` split** — 1159-LOC file split into 4 domain files: `test_security_paths.py`, `test_security_download.py`, `test_security_prompt.py`, `test_security_auth.py`

### Docs
- **Wiki: Post-Processing** — New page `user-guide/post-processing.md` covering variables, examples, behavior limits, troubleshooting
- **Wiki: Circuit Breaker** — New page `user-guide/advanced/circuit-breaker.md` covering state machine, persistence, Prometheus metrics, manual reset
- **Wiki: Ollama Chat API (V9+)** — `user-guide/settings/translation.md` extended with Chat vs. Generate comparison, system prompt / `{series_context}` guide, per-model recommendations

## [0.38.1-beta] - 2026-04-03

### Tests
- **HTTP route tests** — 6 new test files covering `routes/subtitles.py`, `routes/library/`, `routes/wanted/`, `routes/providers.py`, `routes/translate/`, and `bazarr_migrator.py` (Phase 3b test coverage)
- **2 bug fixes via TDD** — `WantedRepository` init call fixed in `routes/wanted/search.py`; `sqlite3.Row.get()` replaced with `dict()` in `bazarr_migrator.py`
- **Flaky time test fixed** — `WantedFailureReason.test.tsx` uses `vi.useFakeTimers()` + frozen timestamp to prevent minute-boundary failures

### Changed
- **Phase 5 refactoring complete** — `wanted_scanner.py` → facade + `wanted_scanner_core.py`; `config.py` → `config_language_data.py` + `config_instances.py` + `config_utils.py`; `AdvancedTab.tsx` → 4 sub-tab components; `Wanted.tsx` → toolbar/filter/row components; `LegacySettings.tsx` reduced to 682 LOC

## [0.38.0-beta] - 2026-04-03

### Security
- **P1 — Provider domain allowlist** — `validate_download_url()` added to `security_utils.py`; all 6 provider download methods now validate URLs against a per-provider domain allowlist before fetching; blocks SSRF via compromised provider responses
- **P2 — Filename sanitization** — `werkzeug.secure_filename()` applied to all provider-supplied filenames before they reach `os.path.splitext` or disk writes; neutralizes path traversal attacks
- **P3 — Prompt injection guard** — subtitle lines and glossary entries are sanitized before LLM prompt construction in `translation/llm_utils.py`; embedded newlines escaped, oversized terms rejected
- **P4 — Magic-byte validation** — downloaded subtitle content validated against expected format signatures (SRT/ASS/VTT); binary payloads rejected before storage
- **P5 — Streaming size cap** — all provider downloads capped at 50 MB via streaming download helper; replaces unbounded `.content` reads
- **F-05 — Webhook signature warning** — `auth.py` now logs a warning when a Sonarr/Radarr webhook arrives without `X-Signature` or `X-Bazarr-Signature` header

### Added
- **Language profile filters API** — `must_contain`, `cutoff`, and `audio_exclude` fields now fully exposed via `GET/PUT /api/v1/language-profiles/:id`; repository serializer and update allowlist updated
- **Video codec scoring** — `video_codec` weight (default 2) added to scoring defaults; `apply_video_codec_bonus()` helper matches codec strings from media metadata
- **Ollama Chat API (V9)** — `use_chat_api` flag in translation config enables Ollama `/api/chat` endpoint alongside legacy `/api/generate`; `series_context` injected as system message for improved translation coherence
- **Circuit breaker state persistence** — breaker open/closed state and failure counters survive restarts via new `circuit_breaker_state` DB table + Alembic migration
- **`@handle_api_error` decorator** — `error_utils.py` provides a reusable decorator for route error handling; applied to cleanup route handlers

### Changed
- **`providers/__init__.py` split** — 1642-line file extracted into `providers/format_validator.py` (magic-byte validation) and `providers/download_manager.py` (streaming download + size cap); all imports backwards-compatible
- **`services/cleanup_scanner.py`** — cleanup business logic extracted from `routes/cleanup.py` (1016 → <400 LOC)
- **`services/standalone_manager.py`** — standalone auto-mode logic extracted from `routes/standalone.py`
- **`frontend/src/api/client.ts` split** — 2151-line file split into 9 domain modules (`core`, `library`, `providers`, `settings`, `system`, `translation`, `wanted`, `health`); backwards-compat re-exports maintained
- **`frontend/src/lib/types.ts` split** — 1301-line file split into 7 domain type files under `frontend/src/types/`; backwards-compat re-exports maintained
- **ROADMAP.md** — updated to reflect v0.37.3 current state; v0.29–v0.37 marked done; v0.38–v0.40 roadmap added
- **`datetime.utcnow()` removed** — all 10 deprecated calls replaced with `datetime.now(UTC)` across `whisper/queue.py`, `nfo_export.py`, and `routes/system/logs.py`

### Removed
- **`providers/whisper_subgen.py`** — dead provider file deleted (replaced by Whisper backend system in v0.35)

### Tests
- **+147 backend tests** — new test files for `routes/cleanup`, `routes/api_keys`, `routes/profiles`, `routes/notifications`, and `whisper/queue`
- **+72 security tests** — `TestValidateDownloadUrl`, `TestFilenameSanitization`, `TestPromptInjectionGuard`, `TestMagicByteValidation`, `TestStreamingCap` appended to `test_security.py`
- **Subtitle health timestamps** — `subtitle_health_results.checked_at` migrated from TEXT to `DateTime(timezone=True)`; in-memory scheduler state uses datetime objects throughout

---

## [0.37.3-beta] - 2026-04-01

### Changed
- **Activity navigation restructure** — "Wanted" promoted to top-level sidebar nav item (alongside Dashboard, Library, Settings); Activity reduced from 5 tabs to 4 clean tabs: Queue, Translations, History, Blacklist
- **Queue tab** — now shows only background batch operations (Wanted Batch Search, Batch Probe, Scanner) with an empty state when idle; translation jobs moved to dedicated Translations tab
- **Translations tab** (new) — shows active and queued translation jobs with live polling; replaces the old "In Progress" tab
- **Badge indicator** — moved from Activity nav item to Wanted nav item (shows count of items still needing subtitles); Translations tab shows badge for active + queued job count

### Removed
- **"Needs Attention" tab** — redundant with the Wanted page (was a filtered view of the same data)
- **"In Progress" tab** — consolidated into the new Translations tab

---

## [0.37.2-beta] - 2026-03-31

### Added
- **AniDB title dump resolver (Tier 4)** — offline `anime-titles.xml.gz` lookup (91 k+ entries, cached 36 h) resolves AniDB ID for standalone anime items even when TVDB/AniList IDs are unknown; enables AnimeTosho to find subtitles for series like "Date A Live" where no external ID is stored

### Fixed
- **AnimeTosho provider** — rewritten with correct two-step API flow (`?show=torrent&id=` to get subtitle attachment list); the old implementation read `files` from the search feed which is no longer included in the AnimeTosho API; result: 72 subtitle results for Date A Live S01E01, 10 for 86: Eighty Six S01E04 (was 0 for both)
- **Provider cache key** — now includes `anidb_id` so a freshly resolved AniDB ID triggers a new provider search instead of returning a stale cache entry
- **Provider search** — fixed occasional hang when a provider thread exceeded its timeout; `ThreadPoolExecutor` is now shut down with `cancel_futures=True` so pending threads do not block the Flask response
- **Vite 8 blank page** — `BUNDLED_DEV` environment variable was not being replaced at build time; switched `manualChunks` from object to function form for rolldown/Vite 8 compatibility
- **Alembic migrations on PostgreSQL** — `env.py` now uses `engine.begin()` to wrap all migration DDL in an explicit transaction; `ALTER COLUMN` for `DateTime` columns now emits `USING` cast clause on PostgreSQL

---

## [0.37.0-beta] - 2026-03-31

### BREAKING CHANGE — Database Migration Required

**All timestamp columns have been migrated from plain TEXT to `DateTime(timezone=True)`.**
The Alembic migration `b0c1d2e3f4a5` reformats stored timestamps from ISO 8601 (`2024-01-15T10:30:00+00:00`) to SQLAlchemy's SQLite format (`2024-01-15 10:30:00`). This runs automatically on startup (`flask db upgrade`). **No manual action required for Docker deployments** — the migration is applied automatically.

Use `scripts/check_datetime_migration.py --db /config/sublarr.db --mode before/after` to verify migration integrity.

### Added
- **ConfirmModal component** — replaces all `window.confirm()` calls with an accessible, styled modal dialog
- **StatisticsRepository** — extracted all statistics queries from route handlers into a dedicated repository
- **`services/retranslation.py`** — business logic for item re-translation extracted from route handlers
- **`scripts/check_datetime_migration.py`** — standalone pre/post migration DB consistency checker (70 columns, 29 tables, row-count snapshot comparison)
- **`useDebounce` hook** — extracted reusable debounce hook into `frontend/src/hooks/useDebounce.ts`
- **`configUtils.ts`** — shared frontend config helpers extracted from settings pages
- **`settingsShared.ts`** — consolidated duplicate `inputStyle` and shared settings UI constants

### Changed
- **TranslationTab refactor** — split 1989-line `TranslationTab.tsx` into 8 focused sub-files under `pages/Settings/translation/` (`TranslationBackendsTab`, `BackendCard`, `PromptPresetsTab`, `GlobalGlossaryPanel`, `TranslationQualitySection`, `TranslationMemorySection`, `OllamaPullSection`, `TemplatePickerModal`)
- **SeriesDetail performance** — episode wanted-items now filtered server-side by `series_id`; eliminates the previous 9999-item full-list fetch
- **`wanted_scanner.py`** moved to `services/wanted_scanner.py` for consistent service-layer placement
- **Session timeout** — now enforced at 8 h by default (was Flask's 31-day default); configurable via `session_timeout_minutes`

### Fixed
- **Security — command injection** — replaced `subprocess(shell=True)` with `shlex.split()` in all subprocess calls
- **Security — IP allowlist** — `allowed_ip_ranges` setting now enforced in `before_request` hook for all non-exempt routes
- **Security — SSRF** — `validate_service_url()` now applied to plugin install URLs and plugin registry fetch
- **Security — webhook auth** — requests are now rejected immediately when no API key is configured
- **Security — path traversal** — `is_safe_path()` added to OCR batch-extract endpoint; corrected reversed argument order in `cleanup_sidecars`
- **Security — health endpoint** — returns HTTP 503 when required services are down (was always 200)
- **`subtitle_processor` route** — removed erroneous `.isoformat()` call when writing to `updated_at` DateTime column
- **Silent error suppression** — replaced bare `except Exception: pass` blocks with `logger.warning()`/`logger.debug()` throughout backend
- **Alembic revision conflict** — resolved duplicate revision ID `a1b2c3d4e5f6`

---

## [0.36.4-beta] - 2026-03-30

### Fixed
- **Health status — Ollama no longer critical** — removed Ollama connectivity from the overall health flag; Ollama is an optional translation backend and its unavailability only affects translation, not core subtitle management; the status bar now correctly shows Online when Sublarr itself is reachable

---

## [0.36.3-beta] - 2026-03-29

### Fixed
- **Preview Player — Firefox subtitle crash (definitive fix)** — replaced `createTrack("/sub.ass")` with `createTrackMem(content, length)` in the libass-wasm worker's `onRuntimeInitialized`; bypasses `ass_read_file()` (which returns NULL in Firefox even with valid WASM FS content) by passing the placeholder ASS directly in memory via `ass_new_track` + `ass_process_data`; real subtitle continues to load post-init via `setTrackByUrl()`

## [0.36.2-beta] - 2026-03-29

### Fixed
- **Preview Player — Firefox subtitle crash** — fixed `ass_read_file` returning NULL in the libass-wasm worker (Firefox); the worker's `onRuntimeInitialized` always calls `createTrack("/sub.ass")` — now initialised with a valid placeholder ASS so the init-time call succeeds; real subtitle is loaded post-init via `setTrackByUrl()` through the worker's message buffer; also fixes CSP `wasm-unsafe-eval` and fallback font (`default.woff2` via `fonts-liberation` in Docker)

## [0.36.1-beta] - 2026-03-29

### Fixed
- **Preview Player — subtitle rendering** — subtitles now render correctly in the preview player; fixed canvas overlay positioning (libass canvasParent inserted inside relative wrapper), worker auth (subContent instead of unauthenticated subUrl), and CJS constructor interop for libass-wasm
- **Preview Player — subtitle toggle latency** — eliminated 10–20 s reappearance delay when toggling subtitles off/on; worker is now kept alive across track changes and reuses `setTrack()`/`freeTrack()` instead of a full WASM worker restart

## [0.36.0-beta] - 2026-03-29

### Added
- **Scoring — video_codec weight** — x264/x265/AV1 codec match adds +2 points to episode and movie scores (Bazarr parity)
- **Language Profiles — mustContain / mustNotContain** — AND-logic filter: only accept subtitles matching ALL mustContain terms; any mustNotContain term rejects (Bazarr parity); new DB columns on `language_profiles`
- **Language Profiles — cutoff** — stop searching for a language once a subtitle is already present on disk
- **Language Profiles — audioExclude** — skip downloading a subtitle if the audio track is already in the target language
- **Provider Infrastructure — CircuitBreaker persistence** — CB OPEN state written to `ProviderStats.disabled_until`; survives application restarts; `is_open` property added
- **Provider Infrastructure — rate-limit throttle** — configurable extended throttle on `ProviderRateLimitError` via `provider_rate_limit_throttle_minutes`
- **Download Quality — upgrade chain tracking** — `upgraded_from_id` foreign key on `subtitle_downloads` records which subtitle was replaced; enables full upgrade audit trail
- **Download Quality — post-download command** — `post_download_command` config executes an arbitrary shell command after each successful download; supports `{subtitle_path}`, `{language}`, `{provider}`, `{score}` variable substitution
- **Sync — manual alass endpoint** — `POST /api/v1/sync/alass` triggers alass subtitle synchronisation on demand

### Added
- **Standalone Mode — Auto-activation** — `is_standalone_mode()` helper auto-activates standalone mode when no *arr is configured; `StandaloneStatus` extended with `arr_configured` and `auto_activated` fields
- **Connections — Standalone scan button** — manual scan button added to the Standalone section in Connection Settings

### Changed
- **Settings — Connections** — removed central API Keys section; API keys are now managed inline within each connection's own settings panel
- **Translation — Beta marking** — Translation card on Settings overview now shows "BETA" pill; Translation Settings page shows a warning banner

### Fixed
- **Language Profiles — mustContain AND logic** — corrected to require ALL terms instead of ANY term (Bazarr parity fix)
- **Post-download hook** — guard added via `getattr(self, 'settings', None)` to prevent crash when settings are not available
- **OpenSubtitles — Anime season-1 collapse** — fallback search now maps S02+ episodes to Season 1 with the original episode number (not absolute episode); `moviehash` stripped from fallback params to allow title-based lookup
- **UI — WebSocket events** — corrected event names (`upgrade_complete`, `wanted_scan_complete`); added `wanted_item_searched` handler
- **UI — Wanted page** — per-row independent loading state (shared `isPending` was spinning all rows simultaneously)
- **UI — Episode Search Panel** — null-safety guards on `target_results` and `source_results`

---

## [0.35.0-beta] - 2026-03-22

### Added
- **Movie Detail — Subtitle Management** — wanted items section below file info shows missing subtitles per language; inline Search / Skip / Re-enable buttons; wired to `/wanted?movie_id=` filter
- **Backend — `/wanted` movie filter** — new `?movie_id=` query param filters wanted items by `standalone_movie_id`; enables movie detail subtitle management without loading the full wanted list

### Changed
- **Series Detail — Episode Grid** — restored full feature set: per-row checkboxes, SubBadge per subtitle language (teal = ASS optimal, purple = SRT upgradeable, orange = missing), audio-track badges, sidecar subtitle actions (delete, download, NFO export, subtitle menu, health badge, preview, edit), batch toolbar (Search / Extract / Translate / Cleanup), Skip / Accept inline actions wired to `useUpdateWantedStatus`
- **Dashboard — AutomationBanner** — subtitle line now shows live "Last completed: X ago" derived from `scannerStatus.last_scan_at`; replaces hardcoded placeholder text
- **Library** — fixed `anime_only=False` filter that was hiding non-anime content; all library entries now visible regardless of type

### Fixed
- **Settings — API Keys** — removed duplicate TMDB and TVDB entries; fixed `updateApiKey` request body format that was causing 400 errors on save
- **Security — CSP / Permissions-Policy** — `Content-Security-Policy` and `Permissions-Policy` response headers added to all responses (F-23)
- **Security — Webhook SSRF** — `validate_service_url()` applied to webhook create and update endpoints; blocks dangerous URL schemes (F-21)
- **Security — Auth warning** — startup `SECURITY WARNING` log emitted when both API key and UI auth are disabled, alerting operators to the open-API exposure (F-17/F-18 root cause)

---

## [0.33.0-beta] - 2026-03-20

### Added
- **Providers — Subf2m** — new subtitle provider supporting 60+ languages via Subf2m.co
- **Providers — Subsource** — new subtitle provider (multi-language, movie & TV)
- **Providers — YIFY Subtitles** — movie-only provider using IMDB-based JSON API
- **Providers — Zimuku** — Chinese subtitle provider (simplified & traditional)
- **Providers — BetaSeries** — French subtitle provider for TV series
- **Providers — Titlovi** — Balkan subtitle provider (Croatian, Serbian, Bosnian, Slovenian, Macedonian)
- **Providers — EmbeddedSubtitles** — integrates embedded subtitle tracks from media files directly into the search and scoring pipeline
- **Subtitle Processing Pipeline** — post-download processing hook; 18 fix functions (HI removal, common formatting corrections, OCR artifact cleanup); configurable per-series via series detail panel
- **Settings — Processing Pipeline** — new settings section for configuring post-processing behavior (fix modules, interjection list)
- **Series Detail — Batch Process** — button to run post-processing on all existing subtitles for a series; progress log modal

### Changed
- **Settings — Fansub / Release Groups** — global release-group preference fields moved from Wanted tab to Scoring tab where they belong conceptually
- **Series Detail — Fansub Preferences** — replaced the always-visible card with a compact toolbar button; active overrides highlighted in accent color; per-series settings in a modal dialog

### Fixed
- **Security — SSRF** — URL validation in `PUT /api/v1/config` now covers dot-notation extension keys (e.g. `whisper.subgen.url`) that previously bypassed the `_URL_FIELDS` check
- **Security — SocketIO log sanitization** — `SocketIOLogHandler` now strips DB-internal error details (table names, column names, query fragments) before emitting to WebSocket clients
- **Backend — startup crash** — `validate_service_url` was imported in `routes/config.py` but never implemented; added full SSRF-safe implementation

---

## [0.32.0-beta] - 2026-03-19

### Changed
- **Settings — Navigation** — Restructured from 7 groups / 23 tabs to 5 logical groups (Connections, Languages & Subtitles, Providers, Automation, System); no tabs removed
- **Providers — Priority** — Replaced move-up/down buttons in edit modal with drag & drop handles on provider tiles

### Added
- **Score Breakdown** — Hover tooltip on score badges in search results shows per-component point breakdown (series title, season, episode, format bonus, provider modifier, etc.)
- **Wanted — Failure Details** — Failed items now show inline error reason, attempt count, and next retry countdown
- **Wanted — Batch Progress** — Progress bar with found/failed counters during "Search All" operation
- **Dashboard — Automation Widget** — New widget showing automation status (enabled/disabled), today's found/failed subtitle stats, last/next run times, and Run Now button
- **Onboarding — Language Step** — New wizard step to configure target and source language during first-time setup
- **Onboarding — Automation Step** — New wizard step to configure automatic search interval and subtitle upgrade behavior

---

## [0.31.0-beta] — 2026-03-19

### Changed
- **Backend — Test Foundation** — added 29 new tests covering `WantedSearchService`, `ProviderManager`, and quality-validation logic; total suite now 736 tests at 47.76% coverage
- **Backend — Type Safety + Lint** — resolved all `ruff` errors and `mypy` type warnings across the entire backend; no new ignores added
- **Backend — File Splits** — 8 oversized files (800–2921 lines) decomposed into focused packages: `routes/hooks/`, `routes/library/`, `routes/wanted/`, `routes/translate/`, `routes/system/`, `routes/tools/`; service packages `translator/` and `wanted_search/`; shared batch state extracted to `routes/batch_state.py`
- **Backend — Architecture** — `providers/registry.py` with `PROVIDER_METADATA` dict replaces three class-level dicts; nested `Settings` views (`GeneralSettings`, `TranslationSettings`, `ProviderSettings`, `MediaServerSettings`, `ScanningSettings`) with read-only delegation; singleton lifecycle via `get_scanner()`/`get_provider_manager()` checking `app.extensions`
- **Frontend — SyncControls split** — `SyncControls.tsx` decomposed into `OffsetTab`, `SpeedTab`, `FramerateTab`, `ChapterTab`, `StandardActions`, `SyncTabBar`; orchestrator retains all state and handlers
- **Frontend — useApi split** — `useApi.ts` decomposed into six domain files: `useLibraryApi`, `useWantedApi`, `useTranslationApi`, `useProvidersApi`, `useIntegrationApi`, `useSystemApi`; barrel re-exports all public hooks
- **Frontend — Error Boundaries** — `ErrorBoundary` component wraps Library, Wanted, and Settings routes; runtime errors are caught per-route instead of crashing the full app

### Fixed
- **Backend — monkeypatch targets** — updated `test_wanted_search_reliability.py` patch paths to point to the submodule where each function is called after the Phase 3 package split
- **Frontend — verbatimModuleSyntax** — added `import type` to all interface-only imports in `VideoPlayer.tsx`, `PlayerModal.tsx`, `SubtitleTrackSelector.tsx` to satisfy `verbatimModuleSyntax: true` in tsconfig
- **Frontend — TypeScript strict errors** — fixed all errors from `tsc --project tsconfig.app.json`: toast call signature (`toast.success/error` → `toast(msg, type)`), `'warning'` toast type (→ `'error'`), missing `RefreshCw` import, `handleDeleteSidecar` return type, duplicate `style` JSX attribute, Recharts `Formatter` type mismatch, duplicate `subscene` provider key, implicit `any` in Logs filter callback, `useSeriesDetail` nullable parameter, missing libass-wasm type declaration

---

## [0.30.0-beta] — 2026-03-16

### Added
- **Standalone — NFO metadata integration** — standalone scanner reads `.nfo` sidecar files to resolve series/movie title, year, TVDB/TMDB ID, and episode metadata without requiring an API lookup; falls back to filename parsing when no NFO is present
- **Standalone — Skip extra files** — trailers, featurettes, samples and other non-episode extras are now excluded from subtitle discovery during standalone filesystem scan; follows Jellyfin/Kodi naming convention (`-trailer`, `-featurette`, `-behindthescenes`, `-deleted`, `-interview`, `-scene`, `-short`, `-sample`, `-theme`); configurable via `standalone_skip_extras` toggle in Settings → Library Sources (advanced)

### Fixed
- **Standalone — symlinks and SQLAlchemy text() compatibility** — `os.walk(followlinks=True)` now follows symlinked directories; raw SQL wrapped in `sqlalchemy.text()` to fix deprecation warnings
- **Standalone — app context** — scanner operations that write to DB now correctly run inside Flask app context to avoid `RuntimeError: No application context`
- **Standalone — library view** — standalone series/movies now appear in Library with correct poster URLs and breadcrumb navigation
- **Standalone — series detail fallback** — SeriesDetail page gracefully handles episodes without a Sonarr instance; subtitle sidecar endpoint falls back to standalone path resolution
- **Standalone — poster endpoint** — path security enforced via `is_safe_path()`; URL generation updated to use `/api/v1/` prefix consistently
- **Standalone — NFO/poster lookup in Season subfolder** — scanner now finds `poster.jpg` and `.nfo` files inside `Season XX/` subdirectories, not only in the series root
- **Settings — nav redirect** — Setup page correctly redirects to `/settings` after initial configuration; `NavLink` `isActive` prop removed (invalid in React Router v6)
- **Wanted — scroll list layout** — replaced hardcoded `calc(100vh - 300px)` with `flex-1 / min-h-0` chain; list now fills the full remaining viewport at any window size

### Changed
- **Dependencies** — jsdom 28 → 29; 13 npm minor/patch updates

---

## [0.29.0-beta] — 2026-03-14

### Added
- **Web Player — Streaming endpoint** — `GET /api/v1/media/stream?path=` serves video files with HTTP 206 range-request support; `is_safe_path()` enforced; `Content-Type` resolved by extension; `SUBLARR_STREAMING_ENABLED` setting (default true) allows disabling the endpoint
- **Web Player — PlayerModal** — portal-based HTML5 `<video>` player with play/pause/seek/volume/fullscreen; opens via "Preview" button on episode cards in SeriesDetail
- **Web Player — ASS/SRT subtitle overlay** — SubtitleOctopus (libass WASM) renders styled ASS subtitles natively in-browser; `subtitles-octopus-worker.js` and `.wasm` served from `/public/`
- **Web Player — Subtitle track selector** — dropdown to switch between all available sidecar subtitle files for the episode; "Off" option disables overlay
- **Web Player — Seek-to-cue** — clicking a cue row in SubtitleEditorModal jumps the player to that timestamp via `onSeekRequest` bridge
- **Web Player — Settings toggle** — `streaming_enabled` toggle in Settings → Automation (advanced section)

---

## [0.28.0-beta] — 2026-03-14

### Added
- **AI Glossary Builder — DB schema** — adds `term_type` (character/place/other), `confidence` (float 0–1), `approved` (boolean) columns to `glossary_entries`; Alembic migration `f1a2b3c4d5e6`
- **AI Glossary Builder — Extractor service** — `glossary_extractor.py` performs frequency analysis over subtitle sidecar files to surface recurring proper-noun candidates without requiring an LLM
- **AI Glossary Builder — Suggest endpoint** — `POST /api/v1/series/<id>/glossary/suggest` triggers auto-detection and returns ranked candidates for human review
- **AI Glossary Builder — TSV export** — `GET /api/v1/glossary/export` downloads all approved glossary terms as a tab-separated file for external use
- **AI Glossary Builder — CRUD extended** — existing `POST/PUT /api/v1/glossary` endpoints accept the new `term_type`, `confidence`, and `approved` fields
- **AI Glossary Builder — Config** — `SUBLARR_GLOSSARY_ENABLED` (default true) and `glossary_max_terms` per-series cap (default 100) in Settings → Translation (advanced section)
- **AI Glossary Builder — LLM injection** — approved terms injected as `<glossary>` system prompt prefix during translation; capped at 50 terms; V8-compatible `term → translation` comma format retained; single-line fast-path added (`Translate to German: {line}`) when subtitle contains exactly one cue
- **AI Glossary Builder — GlossaryPanel UI** — Suggest button (Wand2 icon) triggers candidate detection; candidate list with approve/pre-fill/reject actions; `TermTypeBadge` (character/place/other); Export TSV button; all wired via new `suggestGlossaryTerms` and `exportGlossaryTsv` hooks

---

## [0.27.0-beta] — 2026-03-14

### Added
- **NFO Export — Auto sidecar** — `auto_nfo_export` config flag (off by default) writes an XML `.nfo` file alongside every downloaded or translated subtitle; contains provider, source/target language, score, translation backend, BLEU score, timestamp, and Sublarr version
- **NFO Export — API routes** — `POST /api/v1/subtitles/export-nfo?path=<path>` for single-subtitle export; `POST /api/v1/series/<id>/subtitles/export-nfo` for bulk export of all subtitles in a series; per-file `is_safe_path()` validation enforced on all paths
- **NFO Export — Settings toggle** — `auto_nfo_export` toggle in Settings → Automation (advanced section); expert feature, hidden behind "Show advanced"
- **NFO Export — SeriesDetail button** — `FileCode` button on each subtitle sidecar badge in SeriesDetail triggers single-file NFO export with toast feedback

---

## [0.26.0-beta] — 2026-03-14

### Added
- **Single-Account Login — First-run setup wizard** — on first visit, `/setup` presents two choices: set a password or leave the UI open; no forced registration
- **Single-Account Login — Flask session auth** — `before_request` hook enforces session-or-`X-Api-Key` on all `/api/` routes when enabled; session secret auto-generated and persisted in `config_entries`; bcrypt password hashing
- **Single-Account Login — Auth API** — `GET /api/v1/auth/status`, `POST /auth/setup` (first-run), `POST /auth/login`, `POST /auth/logout`, `POST /auth/change-password`, `POST /auth/toggle`; API key auth (`X-Api-Key`) remains independent
- **Single-Account Login — React routing** — `AuthGuard` component redirects to `/setup` or `/login` as needed; auth pages render full-screen without Sidebar
- **Settings → Security tab** — toggle UI auth on/off; change-password form (shown only when auth enabled)
- **Sidebar — Logout button** — shown when `auth.enabled && auth.authenticated`; navigates to `/login` on success

---

## [0.25.3-beta] — 2026-03-14

### Added
- **List Virtualization — Library table view** — replaced client-side pagination (25/page) with `@tanstack/react-virtual` virtual scroll using the padding-row technique; `<table>/<tr>` DOM structure preserved; sticky header; scroll resets on filter/sort; grid view retains pagination; `VirtualLibraryTable` + `LibraryShared` components extracted to `frontend/src/components/library/`
- **List Virtualization — Wanted list** — Wanted now fetches all matching items in a single request (up to 9 999) and renders with virtual scroll; `useWantedVirtualizer` hook in `frontend/src/components/wanted/VirtualWantedTable.tsx`; removes multi-page navigation

---

## [0.25.2-beta] — 2026-03-13

### Added
- **Subtitle Diff Viewer — Per-cue accept/reject** — `POST /tools/diff` computes a cue-level diff using pysubs2 + difflib.SequenceMatcher; returns structured diff entries (unchanged/modified/added/removed) with timing in seconds. `POST /tools/diff/apply` recomputes the diff server-side, merges accepted/rejected changes into the modified SSAFile (preserving header and styles), creates a `.bak` backup, and writes atomically via `os.replace`. Frontend `SubtitleDiff.tsx` rewritten from CodeMirror merge view to a filterable per-cue table; users can accept or reject each change individually or via Accept All / Reject All; applying navigates back to preview and invalidates the subtitle-content cache.

---

## [0.25.1-beta] — 2026-03-13

### Added
- **CLI — `sublarr search`** — search subtitle providers for all wanted items in a series via `--series-id <id>`; calls `GET /wanted` + `POST /wanted/batch-search`
- **CLI — `sublarr translate`** — translate a subtitle file via `POST /translate/sync`; supports `--force` flag; prints output path (sync) or job ID (queued)
- **CLI — `sublarr sync`** — sync subtitle timing to a video file via `POST /tools/auto-sync`; `--engine ffsubsync|alass`
- **CLI — `sublarr status`** — show active translation jobs and background task state; `--running` to filter in-progress jobs only
- **CLI — Entry point** — `backend/sublarr_cli.py`; configure via `SUBLARR_URL` and `SUBLARR_API_KEY` env vars or `--url`/`--api-key` flags

---

## [0.25.0-beta] — 2026-03-13

### Added
- **Jellyfin — Play-start webhook** — Sublarr now triggers the subtitle search+translate pipeline automatically when Jellyfin starts playing an episode; receives `PlaybackStart` events from the Jellyfin Webhook Plugin; resolves item path via configured Jellyfin/Emby media server instances
- **Settings → Automation — Jellyfin play-translate** — new toggle enables automatic translation on Jellyfin playback start (`SUBLARR_JELLYFIN_PLAY_TRANSLATE_ENABLED`, default off)

---

## [0.24.4-beta] — 2026-03-13

### Added
- **Chapter Detection — ffprobe-based chapter list** — Sublarr reads chapter metadata from video files; results cached per-file (mtime-invalidated) to avoid repeated `ffprobe` calls; path validated via `is_safe_path()`
- **Advanced Sync — Chapter Range** — offset operations can now be scoped to a chapter window; only subtitle events within the selected chapter are shifted; preview mode samples only in-range events
- **SyncControls — Chapter Tab** — new "Chapter" tab visible when chapters are detected; chapter dropdown (title + timestamps), ±offset presets, preview, and two-step confirm-apply flow

---

## [0.24.3-beta] — 2026-03-13

### Added
- **Fansub Preferences — per-series preferred and excluded groups** — configure preferred and excluded fansub groups per series; preferred groups receive a configurable score bonus, excluded groups are effectively filtered out; accessible from Series Detail
- **SeriesFansubPrefsPanel** — new panel in SeriesDetail with comma-separated preferred/excluded group inputs, bonus score field, and Save/Reset buttons

---

## [0.24.2-beta] — 2026-03-13

### Added
- **SeriesSettings — per-series Whisper audio track** — pin a preferred audio track index for Whisper transcription per series; clearing the setting (set to null) resumes automatic track selection
- **SeriesAudioTrackPicker** — new component in SeriesDetail; lazy-loads available audio tracks via ffprobe; dropdown sets the per-series Whisper transcription preference

---

## [0.24.1-beta] — 2026-03-12

### Added
- **OP/ED Detector** — detects Opening and Ending cue regions in subtitle files using ASS style name matching and position/duration heuristics; read-only detection returns `{type, start_ms, end_ms, event_count, method}` without modifying the file; configurable detection window via `SUBLARR_OP_WINDOW_SEC` (default 300 s)

### Changed
- **SubtitleEditorModal — Quality Tools** — added Detect OP/ED button after Remove Credits button

---

## [0.24.0-beta] — 2026-03-12

### Added
- **Credit Remover — `credit_remover.py`** — detects and removes credits-only subtitle lines from ASS/SSA/SRT files using 4 independent heuristics: role markers (`(Translator)`, `(QC)`, etc.), credit prefix patterns (`Credits:`, `Staff:`, etc.), duration heuristic (events near end of file), and isolated capitalized names (`John Smith`); `dry_run` mode for preview without modification
- **`POST /api/v1/tools/remove-credits`** — new endpoint to strip detected credits; `dry_run=true` returns preview of lines that would be removed (capped at 50); `dry_run=false` creates `.bak` backup then writes cleaned file; returns `original_lines`, `cleaned_lines`, `removed`, `backed_up`
- **Config — `credit_threshold_sec`** — new setting (`SUBLARR_CREDIT_THRESHOLD_SEC`, default 90s) controls how many seconds from the end of a file are considered the credits region

### Changed
- **SubtitleEditorModal — Quality Tools** — added Remove Credits button alongside existing Remove HI button

---

## [0.23.0-beta] — 2026-03-12

### Added
- **Batch Translate — `POST /wanted/batch-translate`** — re-translate multiple subtitle files in one request; accepts `item_ids` array; returns per-item success/failure map
- **Batch Search Extended** — `POST /wanted/batch-search` now accepts `series_ids` array for multi-series search in a single call
- **Library — Series Checkboxes** — multi-select series in Library view with floating batch toolbar (Search All Missing)
- **SeriesDetail — Episode Checkboxes** — multi-select episodes with floating batch toolbar (Search / Extract)
- **Filter Presets** — save, load, and delete named filter configurations on Library, Wanted, and History pages; persisted in `filter_presets` DB table via `GET|POST|DELETE /api/v1/filter-presets`
- **Global Search (Ctrl+K)** — fuzzy search across series, episodes, and subtitles; keyboard-accessible command palette
- **Auto-Extract on Scan** — `scan_auto_extract` + `scan_auto_translate` settings; scanner automatically extracts embedded subs on first detection

---

## [0.22.0-beta] — 2026-03-11

### Added
- **Marketplace — GitHub Plugin Discovery** — new Settings → Providers → Marketplace tab; discovers community plugins via `topic:sublarr-provider` GitHub topic search; caches results in `marketplace_cache` DB table with 1-hour TTL
- **Marketplace — Official/Community Badges** — plugins from `official-registry.json` receive a verified "Official" badge; community plugins show a neutral "Community" label; `is_official` flag persisted in DB
- **Marketplace — SHA256 Integrity Verification** — `install_plugin_from_zip()` verifies SHA256 hash before extraction; SHA256 is required (empty string rejected with HTTP 400); prevents install of corrupted or tampered plugins
- **Marketplace — Capability Warnings** — `CapabilityWarningModal` warns users before installing non-official plugins that declare `filesystem` or `subprocess` capabilities; confirmation required before proceeding
- **Marketplace — Installed Plugins DB** — `installed_plugins` table tracks name, version, capabilities, SHA256, plugin dir, and install timestamp; persists across restarts
- **Marketplace — Hot-Reload** — `POST /marketplace/install` hot-reloads the plugin manager after successful installation via `manager.reload()` + `invalidate_manager()`
- **Marketplace — Refresh** — `POST /marketplace/refresh` force-fetches latest plugin list from GitHub, bypassing the 1-hour cache TTL
- **Marketplace — Update Detection** — UI compares installed version against registry version; highlights available updates with a yellow badge
- **Config — `github_token`** — new optional `SUBLARR_GITHUB_TOKEN` setting; used for authenticated GitHub API requests to avoid rate limiting
- **DB Migration `a2b3c4d5e6f7`** — adds `marketplace_cache` and `installed_plugins` tables via Alembic

### Security
- **SSRF Prevention** — `zip_url` validated to be HTTPS-only before download (`urlparse` scheme check)
- **Path Traversal** — `is_safe_path()` applied to all install/uninstall plugin directory operations
- **XSS Prevention** — `github_url` validated with `startsWith('https://')` before rendering as `<a href>`

---

## [0.21.1-beta] — 2026-03-11

### Added
- **Accessibility — Toast `aria-live`** — `ToastContainer` now has `role="status"`, `aria-live="polite"`, and `aria-atomic="true"`; screen readers announce toast messages without interrupting focus
- **Accessibility — Skip-to-Main Link** — visually-hidden skip link added as first focusable element in the render tree; activating it moves focus to `#main-content`; visible on keyboard focus
- **Accessibility — Modal `role="dialog"`** — all 7 modals (`SubtitleEditorModal`, `WidgetSettingsModal`, `GlobalSearchModal`, `SubtitleCleanupModal`, `SyncModal`, `AddProviderModal`, `ProviderEditModal`) now have `role="dialog"`, `aria-modal="true"`, `aria-labelledby` pointing to the modal title, and `autoFocus` on the close button
- **Accessibility — Semantic Tables** — all `<th>` elements in Library, History, Blacklist, and Wanted tables have `scope="col"`; Library sort headers update `aria-sort` dynamically (`ascending` / `descending` / `none`)
- **Accessibility — Form Labels** — `AddProviderModal` and `ProviderEditModal` inputs have `aria-label` or `<label htmlFor>` associations; `SettingRow` renders a semantic `<label>` when `htmlFor` is provided
- **Accessibility — Client-Side Validation** — `AddProviderModal` and `ProviderEditModal` validate required fields on blur and on submit attempt; inline `<p role="alert">` error messages with `aria-invalid` / `aria-describedby` on inputs
- **StatusBadge — Lucide Icons** — each status now renders a lucide icon alongside the color dot for colorblind accessibility (`CheckCircle2`, `XCircle`, `Clock`, `Loader2`, `AlertCircle`, `Search`, `MinusCircle`); `Loader2` animates with `animate-spin`; color dot removed
- **Page-Specific Skeletons** — `LibrarySkeleton`, `TableSkeleton`, `ListSkeleton`, `FormSkeleton` added to `PageSkeleton.tsx`; Library, History, Queue, Blacklist, Wanted, and Settings Suspense boundaries use their matching skeleton instead of the generic one
- **`prefers-reduced-motion`** — CSS media query added to `index.css`; overrides all animation/transition durations to `0.01ms` for users who opt out of motion

### Changed
- **Library Grid — Tablet Breakpoint** — added `md:grid-cols-5` between `sm:grid-cols-4` and `lg:grid-cols-6`; smooths the column jump at 768px viewport
- **Stagger Animation — 300ms Cap** — Library grid cards and Wanted list rows apply `animationDelay: Math.min(i * 30, 300)ms`; late items on large lists no longer appear broken
- **CSS Hover — Remove JS State** — `RecentActivityWidget` and `ProviderTile` replaced `useState`/`onMouseEnter`/`onMouseLeave` background-color handlers with a `.hover-surface:hover` CSS utility class; eliminates unnecessary re-renders

---

## [0.20.0-beta] — 2026-03-10

### Added
- **PostgreSQL — First-Class Support** — full migration guide, PG-compatible Alembic migrations, dialect-aware health endpoints (`GET /database/health`), VACUUM guard (returns 501 on PostgreSQL); `docker-compose.postgres.yml` for batteries-included PG stack; `docs/POSTGRESQL.md` covers fresh install, SQLite→PG migration via pgloader, pool tuning, backup/restore
- **Incremental Metadata Cache** — ffprobe results cached persistently in DB with mtime-based invalidation; `GET /api/v1/cache/ffprobe/stats` and `POST /api/v1/cache/ffprobe/cleanup` endpoints; batch wanted-scanner probes now use cache (`use_cache=True`); eliminates redundant ffprobe calls on unchanged files
- **Background Wanted Scanner — Batch Commits** — scanner now batches all DB writes per series/movie into a single commit (instead of one commit per episode); thread-local `_batch_mode` flag ensures batch mode in the scanner thread never blocks concurrent API request commits; `SUBLARR_SCAN_YIELD_MS` setting (default: 0) adds optional CPU yield between series to reduce contention
- **Parallel Translation Workers — Configurable Count** — `SUBLARR_TRANSLATION_MAX_WORKERS` setting (default: 4) controls the thread pool size of the in-memory job queue; `/translate` async endpoint now routes through the shared job queue (same as `/translate/sync`) so concurrency is always bounded and observable via `GET /api/v1/jobs`
- **Redis Job Queue** — `backend/worker.py` RQ worker entry point with `AppContextWorker` subclass — each job runs inside a Flask app context; `docker-compose.redis.yml` stack with Redis 7 + Sublarr + `rq-worker`; scale workers with `--scale rq-worker=N`; graceful fallback to `MemoryJobQueue` when Redis is unreachable

---

## [0.19.2-beta] — 2026-03-10

### Fixed
- **Remux Engine — mkvmerge wrong track ID** — `_remux_mkvmerge` was referencing an undefined `stream_index` variable (NameError) and the call site was passing `subtitle_track_index` (0-based subtitle-only index, e.g. `0`) instead of the global ffprobe stream index (e.g. `2`); mkvmerge's `--subtitle-tracks !N` flag uses global Track IDs matching ffprobe's `stream_index` — passing `!0` targeted the video track and left the subtitle untouched; now `_remux_mkvmerge` receives and uses the correct global `stream_index`; validated with mkvmerge v92.0 inside Docker

---

## [0.19.1-beta] — 2026-03-10

### Fixed
- **Dockerfile — mkvtoolnix missing** — added `mkvtoolnix` to the Docker image apt-get install step; without it `mkvmerge` was unavailable inside the container and all MKV stream removal jobs failed with "mkvmerge not found"

---

## [0.19.0-beta] — 2026-03-10

### Added
- **Stream Removal — Safe Remux Engine** — remove embedded subtitle streams from video containers without re-encoding; mkvmerge used for MKV/MK3D, ffmpeg for all other containers (MP4, AVI, etc.); backend auto-detected by file extension; ffprobe verification after remux validates duration (±2s), video/audio stream counts, subtitle count (exactly -1), and file size (≥50% of original)
- **Trash-Folder Backups — Configurable Retention** — original video moved to centralized `<media_root>/<remux_trash_dir>/trash/<YYYY-MM-DD>/<file>.<ts>.bak` before each remux (TinyMediaManager-style); absolute trash path supported; falls back to sibling `.bak` on permission error; CoW reflink attempted first on Btrfs/XFS for near-instant copies; `remux_trash_dir` (default `.sublarr`) and `remux_backup_retention_days` (default 7) configurable in Settings → Automation
- **Async Remux Jobs** — `POST /api/v1/library/episodes/<ep_id>/tracks/<index>/remove-from-container` starts a background job; `GET /api/v1/remux/jobs` and `GET /api/v1/remux/jobs/<job_id>` expose status; real-time updates via Socket.IO `remux_job_update` events; optional Sonarr/Radarr folder-monitoring pause during remux
- **Backup Management API** — `GET /api/v1/remux/backups` lists all `.bak` files in trash directories; `POST /api/v1/remux/backups/cleanup` deletes backups older than retention period (supports `dry_run` mode)
- **Undo / Restore** — `POST /api/v1/remux/backups/restore` atomically restores backup to original video path via `os.replace()`; both paths validated with `is_safe_path()` to prevent path traversal; "Undo" button appears in TrackPanel after successful stream removal and restores in one click

---

## [0.18.0-beta] — 2026-03-10

### Added
- **HI Support — Hearing Impaired Preference** — new `hi_preference` setting (`include` / `prefer` / `exclude` / `only`); provider results scored accordingly: `prefer` adds +30, `exclude` / `only` apply ±999 penalty; `hi_removal_enabled` toggle for future HI-tag stripping
- **Forced Subtitle Support — Forced Preference** — new `forced_preference` setting (`include` / `prefer` / `exclude` / `only`) with same ±30/±999 scoring logic; bonuses stack when both HI and forced preferences match
- **TRaSH Scoring Presets — Importable Community Profiles** — `backend/scoring_presets/` package with three bundled presets (`anime`, `tv`, `movies`); `GET /api/v1/scoring/presets`, `GET /api/v1/scoring/presets/<name>`, `POST /api/v1/scoring/presets/import` endpoints; Settings → Events & Hooks → Scoring tab shows preset selector and custom JSON import; import validates schema and calls `invalidate_scoring_cache()`
- **Anti-Captcha Integration — Provider 403 Bypass** — new `CaptchaSolver` class supporting Anti-Captcha.com and CapMonster via identical `createTask` / `getTaskResult` REST API; `anti_captcha_provider` + `anti_captcha_api_key` settings; Kitsunekko calls `_try_solve_captcha_and_retry()` on HTTP 403 — submits reCAPTCHA v2 token and retries; falls back gracefully if no solver configured; Anti-Captcha section added to Providers tab in Settings

---

## [0.17.0-beta] — 2026-03-10

### Added
- **Duplicate Detection — SHA-256 download dedup** — skips provider downloads when SHA-256 hash matches an existing subtitle in the same directory; stale hash entries are auto-cleaned on startup; toggleable via `SUBLARR_DEDUP_ON_DOWNLOAD`; hash registered on every successful file write
- **Smart Episode Matching — multi-episode + OVA/Special** — multi-episode filenames (`S01E01E02`) parsed to full episode list; OVA/Special/SP detection via guessit + filename regex; `release_group`, `source`, `resolution`, `absolute_episode` propagated to `VideoQuery` for all providers
- **Video Hash Pre-Compute** — `file_hash` computed once in `build_query_from_wanted()` and reused across all providers; eliminates redundant file reads when multiple providers are queried in parallel
- **Release Group Filtering** — include/exclude subtitle results by release group, codec, or source tag; score bonus for preferred groups; release metadata auto-extracted from filename via guessit; configurable at Settings → Wanted
- **Provider Result Re-ranking** — auto-adjusts per-provider score modifiers from download history; formula: success rate + avg score vs. global average + consecutive failure penalty; throttled hourly; preview endpoint and manual trigger available
- **Subtitle Upgrade Scheduler** — periodic re-check for higher-quality subtitles; eligibility: score < 500 OR non-ASS format; configurable `upgrade_scan_interval_hours` at Settings → Automation; manual trigger via `/tasks/upgrade-scan/trigger`
- **Translation Quality Dashboard** — daily quality trend chart (avg score + issue count) and per-series quality table (sortable, color-coded bars) added to Statistics page
- **Custom Post-Processing Scripts — `subtitle_downloaded` event** — `subtitle_downloaded` event now emitted from `save_subtitle()`; shell hooks at Settings → Events & Hooks receive `SUBLARR_SUBTITLE_PATH`, `SUBLARR_PROVIDER_NAME`, `SUBLARR_SCORE`, `SUBLARR_LANGUAGE`, and `SUBLARR_SERIES_TITLE` environment variables

---

## [0.15.2-beta] — 2026-03-03

### Added
- **Activity — Parsed media titles** — file column now shows parsed series/episode name and episode number instead of raw filename; full path still accessible in the expanded row; `parseMediaTitle()` utility added to `lib/utils.ts`
- **History — Blacklist confirmation dialog** — ban icon on history entries now opens a confirmation modal showing provider and title instead of blacklisting immediately; optional "Also delete subtitle file" checkbox deletes the sidecar file and invalidates the history cache in one atomic flow
- **SeriesDetail — Delete confirmation dialog** — deleting a subtitle sidecar now opens a confirmation modal with an "Also add to blacklist?" checkbox; when checked, the provider record is looked up from `subtitle_downloads` and added to the blacklist before the file is moved to trash
- **Activity — Expanded row layout** — expanded detail row redesigned with cleaner label/value grid, stats section, and better visual hierarchy

### Fixed
- **Wanted — `wanted_auto_translate=False` not respected** — `process_wanted_item()` always started a translation job regardless of the `wanted_auto_translate` setting; now the flag is checked and translation is skipped when disabled
- **Backend — `DELETE /library/subtitles`** — accepts optional `blacklist: bool` body parameter; when `true`, looks up the provider record in `subtitle_downloads` (LIKE-match on video base path + language) and calls `add_blacklist_entry()` before trashing the sidecar

---

## [0.15.1-beta] — 2026-03-01

### Fixed
- **App — SPA 404 on page reload** — `static_url_path=""` caused Flask's built-in static file route to intercept `/wanted`, `/library` etc. and return 404 before the `serve_spa()` catch-all; fixed by setting `static_folder=None` so only the custom handler runs
- **App — PostgreSQL startup warnings** — `rowid` in `wanted_items` dedup query replaced with `id` (primary key); `MIN(title)` aggregate added to search index rebuild query to satisfy PostgreSQL GROUP BY rules; `_patch_pre_alembic_columns()` detects and adds the `source` column to `subtitle_downloads` for databases created before Alembic was introduced
- **Scoring — `_DEFAULT_EPISODE_WEIGHTS` import** — re-exported from `db.scoring` so `routes/hooks.py` can import them without reaching into the repository layer

---

## [0.15.0-beta] — 2026-03-01

### Added
- **Sidebar — Update available badge** — a pulsing badge appears in the sidebar when a newer GitHub release is available; the version is fetched from the GitHub Releases API once on load and cached; clicking opens the release page directly

### Fixed
- **Wanted — Search and download** — provider search and download were broken due to missing Flask app context in background threads and stale cache; fixed by passing the app instance explicitly and resetting the provider cache on each call

---

## [0.14.2-beta] — 2026-03-01

### Added
- **Wanted — Extracted status** — extracting an embedded subtitle no longer removes the item from Wanted; instead it stays visible with a new teal `Extracted` badge so the user can see what was extracted and trigger translation or cleanup as a follow-up step
- **Wanted — Sidecar Cleanup** — new `POST /api/v1/wanted/cleanup` endpoint and matching UI button (with confirmation dialog) that deletes non-target-language `.ass`/`.srt` sidecar files next to media files of extracted items; supports `dry_run` mode and optional `item_ids` filter; path-traversal protected via `is_safe_path()`
- **Wanted — Extracted filter tab** — new filter tab in the status row allows filtering the Wanted list to show only items with status `extracted`

### Changed
- **Wanted — Extract behavior** — `PUT /wanted/<id>/status` now accepts `extracted` as a valid status value in addition to `wanted`, `ignored`, `failed`

---

## [0.14.1-beta] — 2026-03-01

### Added
- **Library — Grid/Thumbnail view** — toggle button (table ↔ grid) next to series/movies tabs; grid renders poster images from Sonarr/Radarr with missing-count badge; preference persisted to `localStorage`; fallback film-slate SVG when no poster available
- **Library — Status and profile filters** — dropdown to filter items by status (all / has missing / complete) and by profile name; filtering applied client-side via `useMemo` with no additional API calls
- **Wanted — Error and retry display** — failed wanted items now show the failure reason as a truncated `⚠ message` tooltip in the status column; upcoming retry time shown as `Retry: Xm/Xh` below the badge when `retry_after` is set
- **Settings — Search field** — text input at the top of the settings sidebar filters tabs by name in real-time; Migration tab is excluded from search results regardless of the Advanced toggle
- **SeriesDetail — EpisodeActionMenu** — replaces 8 unlabelled icon-only action buttons with two primary labelled buttons (Search, Edit) and a `⋯ More` dropdown grouped by category (Preview/Compare, Timing, Analyse, History); extracted into standalone `EpisodeActionMenu` component

### Fixed
- **Sidebar — Version display** — version fallback changed from the hardcoded `v0.1.0` to `v…` while the health endpoint is loading; version now always reflects `backend/VERSION` correctly
- **i18n — SeriesDetail action buttons** — all 12 episode action button tooltips (Preview, Edit, Compare, Sync Timing, Auto-Sync, Video Sync, Health Check, Embedded Tracks, Search, Interactive Search, History, Back) were hardcoded English; replaced with `t('library:episode_actions.*')` keys available in both DE and EN
- **i18n — Wanted page** — "Scan Embedded" button label, "Scanning…" state text, and "Upgrades Only (N)" filter badge were hardcoded; replaced with `t('library:wanted.*')` keys
- **i18n — FilterBar / FilterPresetMenu** — "Add filter", "Clear all", "Presets", "No saved presets", "Preset name…", "Save current filters" were hardcoded English; now use `t('common:filters.*')` keys
- **Settings — Migration tab visibility** — Migration tab was always visible in the System group; now only rendered when the Advanced toggle is active and the settings search field is empty

### Changed
- **Statistics — empty state message** — placeholder text updated to mention subtitle searches in addition to translations so users understand both workflows populate the chart
- **Statistics — download tracking** — `record_subtitle_download()` in `db/providers.py` now also writes to the `daily_stats` table via `record_stat()`; provider downloads were previously invisible on the Statistics page (only translation jobs were tracked)

---

## [0.14.0-beta] — 2026-03-01

### Added
- **Provider UI — Disable vs. Remove** — Power button grays out a provider tile in-grid (50% opacity, "Disabled" badge) while Trash button removes it to the `+` pool entirely; new `providers_hidden` config key separates "off but visible" from "removed from grid"
- **Provider — Subscene** — 55-language community subtitle database, no account required; HTML scraping with BeautifulSoup4, rate limit 10/60 s
- **Provider — Addic7ed** — 36 languages, TV-series specialist with episode-exact matching; optional login credentials increase daily download limit; BeautifulSoup4, rate limit 10/60 s
- **Provider — TVSubtitles** — 35 languages, TV-series only, no auth; BeautifulSoup4, rate limit 15/60 s
- **Provider — Turkcealtyazi** — Turkish subtitle community site, login required; BeautifulSoup4, rate limit 10/60 s
- **Language expansion** — `_LANGUAGE_TAGS` expanded from 25 to ~70 ISO 639-1 codes; `SUPPORTED_LANGUAGES` constant with 63 ordered entries served via `GET /api/v1/languages` (cached 1 h)
- **LanguageSelect component** — searchable dropdown for source/target language settings that updates both the language code and `_name` fields simultaneously

### Changed
- **Settings — source/target language** — fields now use the new `LanguageSelect` dropdown instead of plain text inputs
- **Provider reactive health checks** — status is fetched on-demand only (no background polling); `ProviderManager.update_providers()` does selective enable/disable without full reinit; `providers_hidden` key excluded from provider reinit trigger
- **Provider UI grid** — complete tile-grid redesign: ProviderTile shows status badge, success rate, language count, and credential type; AddProviderModal replaces flat list with searchable cards; ProviderEditModal uses structured config_fields; header shows `N active / M configured` counts; `+` tile only visible when hidden providers exist
- **CI** — `actions/checkout`, `actions/setup-node`, `actions/setup-python` bumped to v6

---

## [0.13.2-beta] — 2026-02-28

### Security
- **Path traversal hardening** — `is_safe_path()` from `security_utils` now enforced on all 8 remaining routes that accepted user-supplied file paths: `tools.py`, `video.py`, `whisper.py`, `spell.py`, `integrations.py`, `webhooks.py`, `translate.py` (4 endpoints + batch directory), `subtitles.py`; inline ad-hoc `os.path.abspath().startswith()` checks replaced throughout (CRITICAL)
- **WebSocket authentication** — Socket.IO `connect` handler now rejects connections with an invalid or missing API key when `SUBLARR_API_KEY` is set; frontend `WebSocketContext` passes the key via socket `auth` dict (HIGH)
- **Secret masking in API responses** — `get_safe_config()` extended to deep-mask JSON blob fields (`sonarr_instances_json`, `radarr_instances_json`, `media_servers_json`) — credential sub-keys (`api_key`, `password`, `token`, `secret`, `pin`) replaced with `"***"`; `notification_urls_json` always masked; `routes/config.py` blocklist extended with 8 additional sensitive keys (HIGH)
- **Request size limit** — `MAX_CONTENT_LENGTH = 16 MB` added to Flask app factory to prevent DoS via oversized request bodies (HIGH)
- **Hook script path restriction** — `create_hook` and `update_hook` now validate `script_path` against `/config/hooks/` using `is_safe_path()`; arbitrary filesystem execution blocked (HIGH)
- **SQL injection in Bazarr migrator** — table names read from the Bazarr SQLite file validated with `^[a-zA-Z_][a-zA-Z0-9_]*$` regex before interpolation into queries; invalid names skipped with a warning (HIGH)
- **XZ decompression bomb protection** — `AnimeTosho._decompress_xz()` now enforces a 10 MB limit on decompressed output; payloads exceeding the limit raise `ValueError` (MEDIUM)
- **Container hardening** — port binding changed from `0.0.0.0` to `127.0.0.1`; `read_only: true` + `tmpfs: [/tmp]` added to `docker-compose.yml` (MEDIUM)

### Changed
- **Dev/prod requirements split** — test and lint tools (`pytest`, `ruff`, `mypy`, `bandit`, `locust`, etc.) moved from `requirements.txt` to new `requirements-dev.txt`; production image no longer installs dev dependencies
- **CI** — backend job now installs `requirements-dev.txt` alongside `requirements.txt` so lint and test tools are available

---

## [0.13.1-beta] — 2026-02-28

### Added
- **Sidecar discovery APIs** — `GET /api/v1/library/series/<id>/subtitles` scans all episode files in parallel (ThreadPoolExecutor) and returns sidecar metadata keyed by Sonarr episode ID; `GET /api/v1/library/episodes/<id>/subtitles` for single-episode scan; response includes path, language, format, size, and mtime for each sidecar file
- **Sidecar delete API** — `DELETE /api/v1/library/subtitles` moves one or more sidecar files to a `.sublarr_trash/` folder (manifest.json per entry) instead of permanently deleting; only files inside `SUBLARR_MEDIA_PATH` are accepted — path-traversal attempts return 403
- **Trash management APIs** — `GET /api/v1/library/trash` lists recoverable files; `POST /api/v1/library/trash/<id>/restore` moves the file back; `DELETE /api/v1/library/trash/<id>` permanently removes it; auto-purge of entries older than `subtitle_trash_retention_days` (default: 7 days) runs on every delete call
- **Batch delete API** — `POST /api/v1/library/series/<id>/subtitles/batch-delete` removes sidecars across all episodes of a series filtered by language and/or format; all deletions go through the trash system
- **Inline sidecar badges** — SeriesDetail episode rows now show a badge for every sidecar file found on disk (language + format label); non-target-language sidecars are displayed in a dimmed style with a × delete button; clicking × soft-deletes the file and immediately refreshes the row
- **Subtitle Cleanup Modal** — series-level "Clean up" button opens a modal grouped by language showing file count and total size per language; "Keep target languages only" quick action pre-selects all non-target languages for deletion; preview shows file count and MB to be moved to trash before confirming
- **Live extraction progress** — `batch-extract-tracks` emits a `batch_extract_progress` WebSocket event after each episode; SeriesDetail shows a progress banner (file name + `X / N episodes`) with a progress bar and animated spinner while extraction is running; Extract button is disabled during the operation
- **Activity page visibility** — `batch-extract-tracks` now creates a DB job record (`running` → `completed`/`failed`) so every extraction run appears on the Activity page with succeeded, failed, and skipped episode counts; the job is visible within one poll cycle (~3 s) of starting
- **Always-visible series toolbar** — new action row pinned to the SeriesDetail hero header containing three buttons: "Extract Tracks" (triggers `batch-extract-tracks` for the whole series, shows live X/N counter), "Clean up" (opens Subtitle Cleanup Modal), and "Search N missing" (moved here from the language row); all three actions are available without selecting individual episodes
- **Auto-cleanup settings** — three new config fields: `auto_cleanup_after_extract` (boolean toggle), `auto_cleanup_keep_languages` (comma-separated ISO 639-1 codes, e.g. `de,en`), `auto_cleanup_keep_formats` (`ass` / `srt` / `any`); when enabled, sidecars not matching the keep rules are moved to trash automatically at the end of each `batch-extract-tracks` run
- **Settings UI** — three new fields added to the Automation tab; `subtitle_trash_retention_days` field also added to control automatic trash purge interval
- **Wanted Batch Search card** — `useWantedBatchStatus()` was previously wired but never rendered; now shown as an amber card with a progress bar and found/failed/skipped item counts while a batch search is running
- **Batch Probe card** — live progress card appears while `batch-probe` is running; shows total tracks scanned, found, extracted, and failed counts plus the currently processed file path; teal accent with animated `Layers` icon
- **Wanted Scanner card** — new `GET /api/v1/wanted/scanner/status` endpoint exposes the full live state of the background wanted scanner (`is_scanning`, `is_searching`, phase label, current/total progress, added/updated counters); rendered as a green card with an optional phase badge and progress bar; adaptive polling — 3 s while active, 30 s idle
- The Queue page now shows all four background operations simultaneously: Batch Translation, Wanted Batch Search, Batch Probe, and Wanted Scanner — each with a distinct colour accent and its own progress indicator

### Changed
- **Subtitle badge semantics** — three visual states: teal = ASS/embedded-ASS (optimal), violet = SRT/upgradeable, orange = missing; non-target-language sidecar files shown in a separate dimmed group with × delete button
- **Language code normalisation** — `normLang()` maps ISO 639-2 three-letter codes (`ger`, `eng`, `jpn`, `fre`, …) to ISO 639-1 two-letter codes (`de`, `en`, `ja`, `fr`, …) so MKV track tags and sidecar filenames no longer generate duplicate badges for the same language
- **SeriesDetail subtitle column** — changed from a fixed `w-40` (160 px) width to `flex-1 min-w-[200px]` so badge rows expand to fill available space and avoid excessive wrapping on wide screens
- **Sidecar query live refresh** — `['series-subtitles']` TanStack Query polls every 4 s while extraction is running; on completion both `['series-subtitles']` and `['series']` are invalidated so episode rows update without a manual reload
- **Queue page polling** — job list refetch interval reduced from 15 s to 3 s so short-lived translation jobs are reliably visible while the Queue page is open

### Fixed
- **Batch-extract series_id 400** — `batch_extract` read `page.get("items", [])` but `get_wanted_items()` returns `{"data": [...]}`, causing every series-level extraction triggered from SeriesDetail to return 400 "item_ids or series_id required"; fixed to `page.get("data", [])`
- **Batch-probe deadlock** — a database error inside `get_wanted_items()` during a probe run left `probe.running = True` permanently until process restart; the call is now wrapped in try/except so the flag is always cleared on failure
- **wanted_item_searched event dropped** — the `wanted_item_searched` signal was emitted in `routes/wanted.py` but never registered in `events/catalog.py`, causing the event to be silently discarded by the unknown-name guard in `emit_event()`; catalog entry and signal registration added
- **Duplicate language badges** — `ger` MKV track tag and target language `de` previously rendered as two separate badges; `normLang()` now normalises both sides before comparison so they collapse to a single badge


---

## [0.12.3-beta] — 2026-02-28

### Security
- **ZIP Slip** — `marketplace.py` plugin installation now uses `safe_zip_extract()` that validates every entry before extraction (CRITICAL)
- **Git clone SSRF/RCE** — `validate_git_url()` enforces HTTPS + domain allowlist (github.com, gitlab.com, codeberg.org) for plugin installs (CRITICAL)
- **Path traversal** — `is_safe_path()` guard added to video segment, audio waveform/extract and OCR endpoints (HIGH)
- **Symlink deletion bypass** — `dedup_engine.py` now skips symlinks and validates paths against `media_path` before deletion (HIGH)
- **Hook env injection** — `sanitize_env_value()` strips newlines and null-bytes from event data before passing to shell scripts (HIGH)
- **CORS wildcard Socket.IO** — replaced `"*"` with configurable `SUBLARR_CORS_ORIGINS` (default: localhost dev origins) (MEDIUM)
- New `backend/security_utils.py` — canonical security utilities used by all of the above

### Changed
- **CI** — paths-filter skips backend/frontend jobs when only the other side changed; concurrency cancels duplicate runs
- **Claude Code Review** — project context in review prompt; concurrency cancels stale reviews on new commits

---

## [0.12.0-beta] — 2026-02-23

### Added
- **Settings UX Redesign** — card-based sub-grouping in all tabs; each logical block has a header with icon, title, description and optional connection badge
- **SettingsCard component** — reusable card wrapper with divided body rows and ConnectionBadge slot
- **ConnectionBadge component** — 4-state indicator (connected/error/unconfigured/checking) for Sonarr, Radarr and media server tabs
- **Advanced Settings toggle** — global "Advanced" checkbox in the Settings header persisted to localStorage; hides annotated advanced fields by default with orange left-border marker
- **SettingRow descriptions** — all 38 config fields now show always-visible description text beneath each label; 10 fields marked as advanced
- **InfoTooltip improvements** — ESC-key dismiss, keyboard focus/blur handlers, full ARIA accessibility (`aria-describedby`, `role="tooltip"`, `useId`), `motion-safe:` animation prefix
- **Dirty-state Save button** — Save button disabled and grayed when no changes exist; enabled with amber indicator when fields differ from loaded config
- **Navigation warning** — `useBlocker` (React Router v6) + `window.beforeunload` prevent accidental navigation away with unsaved changes
- **ProvidersTab descriptions** — credential and endpoint fields annotated with contextual help text
- **MediaServersTab & WhisperTab descriptions** — all SettingRow fields annotated
- **TranslationTab descriptions** — backend credential fields annotated; PromptPresetsTab shows available template variables
- **MigrationTab improvements** — hardcoded Tailwind color classes replaced with CSS custom properties; context header added

---

## [0.11.1-beta] — 2026-02-22

### Added
- **Scan Auto-Extract** — `wanted_auto_extract` + `wanted_auto_translate` settings; scanner
  extracts embedded subs immediately on first detection when enabled
- **Batch Extract Endpoint** — `POST /api/v1/wanted/batch-extract` extracts embedded subs
  for multiple wanted items in one request
- **Multi-Series Batch Search** — `POST /api/v1/wanted/batch-search` now accepts `series_ids`
  array to trigger search across multiple series at once
- **SeriesDetail Batch Toolbar** — episode checkboxes with Search / Extract bulk actions
- **Library Batch Toolbar** — series checkboxes with Search All Missing bulk action

---

## [0.11.0-beta] — 2026-02-22

### Added
- **Track Manifest** (Phase 29) — list all embedded subtitle/audio streams in MKV files, extract them as standalone files, or use one as the translation source; TrackPanel component in Library/Series Detail
- **Video Sync Backend** (Phase 30) — `POST /api/v1/tools/video-sync` starts async ffsubsync/alass job; `GET` polls progress; fallback timeout 300s
- **Video Sync Frontend** (Phase 31) — SyncModal with engine selector (ffsubsync / alass), live progress bar; auto-sync after download configurable per-download
- **Waveform Editor** (Phase 32) — Waveform tab in the subtitle editor: wavesurfer.js visualization with per-cue region markers; backend extracts audio via ffmpeg with in-memory waveform cache
- **Format Conversion** (Phase 33) — convert ASS ↔ SRT ↔ SSA ↔ VTT via pysubs2; convert dropdown in TrackPanel for any non-image subtitle track
- **Batch OCR Pipeline** (Phase 34) — async `POST /api/v1/ocr/batch-extract` + `GET /api/v1/ocr/batch-extract/<job_id>` for extracting text from PGS/VobSub image-based subtitle tracks via Tesseract; parallel 4-worker frame processing
- **Quality Fixes Toolbar** (Phase 35) — one-click editor buttons: Overlap Fix, Timing Normalize, Merge Lines, Split Lines, Spell Check; all endpoints create `.bak` backup before modifying

### Fixed
- ESLint `react-hooks/set-state-in-effect` in `SubtitleEditorModal` — replaced synchronous `setState` calls in `useEffect` with React's "adjust during render" pattern

---

## [0.10.0-beta] — 2026-02-22

### Added
- **Context Window Batching** (Phase 19) — subtitle cues grouped into context-window-aware chunks for coherent LLM translation
- **Translation Memory Cache** (Phase 20) — SHA-256 exact-match + difflib similarity cache avoids retranslating identical/near-identical lines; `.quality.json` sidecar file tracks per-line scores
- **Per-Line Quality Scoring** (Phase 21) — LLM scores each translated line 0–10; low-scoring lines retried automatically; quality badge in Library/Series Detail
- **Bulk Auto-Sync** (Phase 22) — auto-sync buttons in Library, Series Detail, and subtitle editor; `POST /api/v1/tools/bulk-auto-sync` batch endpoint
- **Machine Translation Detection** (Phase 23) — detects OpenSubtitles `mt`/`ai` flags; orange MT badge on search results and in Library
- **Uploader Trust Scoring** (Phase 24) — 0–20 score bonus based on provider uploader rank; emerald Trust badge for top-ranked uploaders
- **AniDB Absolute Episode Order** (Phase 25) — `anidb_sync.py` fetches anime-lists XML weekly; providers query `absolute_episode` for correct numbering; routes/anidb_mapping.py + db/repositories/anidb.py
- **Whisper Fallback Threshold** (Phase 26) — configurable minimum Whisper confidence score; subs below threshold fall back to LLM retry
- **Tag-Based Profile Assignment** (Phase 27) — Sonarr/Radarr series/movie tags automatically assign language profiles via `TagProfileMapping` table; processed in webhook handler
- **LLM Backend Presets** (Phase 28) — 5 built-in prompt templates (Anime, Documentary, Casual, Literal, Dubbed); Settings UI "Add from Template" button; user-editable custom presets

### Fixed
- `_translate_with_manager`: `batch_size` chunking now applied correctly (regression in v0.9.6)
- Prompt presets: `{source_language}` / `{target_language}` placeholders substituted at runtime, not stored pre-substituted

---

## [0.9.6-beta] — 2026-02-21

### Fixed
- Zombie jobs: jobs stuck in "running" state after backend restart are cleaned up on startup
- Wanted page: pagination counter now reflects active filter, not full DB total
- Duplicate `wanted_items`: `UniqueConstraint(file_path, target_language, subtitle_type)` prevents race-condition duplicates
- `get_series_missing_counts()`: excludes `existing_sub = 'srt'` and `'embedded_srt'` (upgrade candidates) from "missing" count

---

## [0.9.5-beta] — 2026-02-21

### Added
- Global Glossary — per-language term overrides applied during all translations; configurable in Settings → Translation
- Per-Series Glossary — series-specific term overrides; accessible from Series Detail
- Provider test: works without explicit `Content-Type: application/json` header (`force=True` JSON parsing)

---

## [0.9.0-beta] — 2026-02-16

### Added
- Plugin architecture with hot-reload for custom subtitle providers
- Plugin discovery from `/config/plugins/` with manifest validation
- Plugin-specific configuration stored in `config_entries` database table
- Watchdog-based hot-reload with 2-second debounce (opt-in via `plugin_hot_reload`)
- Plugin developer template and documentation

- **Gestdown** — Addic7ed proxy with REST API, covers both Addic7ed and Gestdown content
- **Podnapisi** — Large multilingual database with XML API and lxml parsing
- **Kitsunekko** — Japanese anime subtitles via HTML scraping (BeautifulSoup optional)
- **Napisy24** — Polish subtitles with MD5 file hash matching (first 10MB)
- **Whisper-Subgen** — External ASR integration, returns low-score placeholder in search
- **Titrari** — Romanian subtitles via polite scraping (no auth required)
- **LegendasDivx** — Portuguese subtitles with session authentication and daily limit tracking

- Per-provider response time tracking with weighted running average
- Auto-disable after consecutive failure threshold (default: 10 failures)
- Configurable cooldown period (`provider_auto_disable_cooldown_minutes`, default: 30 min)
- Provider health dashboard with success rate, response time, and download counts

- **DeepL** backend with glossary caching by (source, target) language pair
- **LibreTranslate** backend for self-hosted translation (line-by-line for 1:1 mapping)
- **OpenAI-compatible** backend supporting any OpenAI API endpoint with CJK hallucination detection
- **Google Cloud Translation** backend with fresh client per call for credential rotation
- Per-profile backend selection in language profiles
- Automatic fallback chains with configurable backend priority
- Circuit breakers per translation backend (reuses provider circuit breaker pattern)
- Translation quality metrics tracked per backend

- **Plex** support with lazy `plexapi` connection (optional dependency)
- **Kodi** support with JSON-RPC `VideoLibrary.Scan` (directory-scoped)
- Unified media server settings page with multi-server configuration
- `MediaServerManager.refresh_all()` notifies all configured servers after subtitle changes
- Legacy Jellyfin configuration auto-migrated to new multi-server format

- **faster-whisper** backend with lazy model loading and device/compute_type caching
- **Subgen** backend for external Whisper API integration
- Case D translation pipeline: automatic Whisper fallback when all providers fail
- Whisper job queue with configurable max concurrency and progress via WebSocket
- Audio extraction via ffmpeg pipe (no temp files)
- Language detection validation against expected source language

- Folder-watch operation without Sonarr/Radarr dependency
- **TMDB** metadata lookup (requires API key)
- **AniList** metadata lookup (no API key required, 0.7s rate limiting)
- **TVDB** metadata lookup with 24h JWT token caching
- Anime detection via multi-signal heuristic (bracket groups, fansub groups, CRC32, absolute numbering)
- `guessit`-based filename parsing with anime-aware mode
- `MediaFileWatcher` with per-path debounce and file stability checks
- `StandaloneScanner` groups files by series for efficient metadata lookup
- Standalone items integrate with existing Wanted pipeline

- Multi-signal forced subtitle detection (ffprobe flags, filename patterns, title analysis, ASS style analysis)
- Per-series forced subtitle preference (disabled/separate/auto) in language profiles
- OpenSubtitles `foreign_parts_only` filter for native forced search
- Post-search forced classification for providers without native support
- Forced subtitle type badges and filter buttons in Wanted UI

- Internal event bus using `blinker` with signal isolation namespace
- 22+ business events published (subtitle_downloaded, translation_complete, provider_failed, etc.)
- Shell script hooks with environment variable payload and configurable timeouts
- Outgoing webhooks with HTTP POST, JSON payload, and retry logic on failure
- Event catalog with versioned payload schemas (CATALOG_VERSION=1)
- SocketIO bridge for real-time event forwarding to frontend

- Configurable scoring weights (hash, series, year, season, episode, release_group, ASS bonus)
- Per-provider score modifiers (-100 to +100 range)
- Scoring cache with 60s TTL and config-change invalidation

- English and German translations for entire UI
- `react-i18next` with static JSON imports (no HTTP backend)
- Language preference stored in localStorage (`sublarr-language`)
- `LanguageSwitcher` component in header

- Dark/light theme toggle with system preference detection
- Theme stored in localStorage (`sublarr-theme`) with 3 states: dark, light, system
- Inline script in `index.html` prevents flash of wrong theme before React hydration
- CSS variable-based theming

- Full backup (config + database as ZIP) with in-memory buffer
- Scheduled automatic backups with configurable interval
- Restore from ZIP upload via Settings UI
- Backup rotation with configurable retention count

- Recharts-based charts with responsive containers
- Time-range filters (7d, 30d, 90d, all)
- Daily stats, provider usage, translation backend performance, format distribution
- Subtitle download and upgrade history visualization

- Timing adjustment (centisecond precision, H:MM:SS.cc format)
- Encoding fix (detect and convert to UTF-8)
- Hearing impaired tag removal
- Style stripping (ASS to plain text)
- All tools create `.bak` backup before modification
- Path traversal prevention via `os.path.abspath` validation

- OpenAPI 3.0.3 specification at `/api/v1/openapi.json` with 65+ documented paths
- Swagger UI at `/api/docs` for interactive API exploration
- `apispec` + `apispec-webframeworks` for YAML docstring-based spec generation
- X-Api-Key security scheme for authenticated endpoints

- Incremental wanted scan with timestamp tracking (only rescans modified items)
- Full scan forced every 6th cycle as safety fallback
- Parallel ffprobe via `ThreadPoolExecutor` (max 4 workers per series)
- Parallel wanted search processing (removed 0.5s inter-item delay)
- Route-level code splitting with `React.lazy` for all 13 page components
- `PageSkeleton` loading component for Suspense fallback

- Extended `/health/detailed` with 11 subsystem categories
- Translation backend health checks per instance
- Media server health checks per instance
- Whisper backend health reporting
- Sonarr/Radarr connectivity checks across all configured instances
- Scheduler status reporting

### Changed
- **Architecture** — Application Factory pattern (`create_app()`) with 15 Flask Blueprints (from monolithic `server.py`)
- **Database** — Split `database.py` into `db/` package with 9 domain modules (from monolithic 2153-line file)
- **Frontend** — React 19 + TypeScript + Tailwind v4 (upgraded from React 18 + Tailwind CSS)
- **Translation** — Ollama configuration moved from dedicated tab to unified Translation Backends tab
- **Settings** — Split 4703-line `Settings.tsx` monolith into 7 focused tab modules under `Settings/` directory
- **Version numbering** — Changed from v1.0.0-beta to v0.9.0-beta (standard pre-release convention -- v1.0.0 reserved for stable release)
- **Gunicorn** — Single worker mode required for Flask-SocketIO WebSocket state consistency

### Fixed
- Case-sensitive email uniqueness in provider configurations
- Hardcoded version strings ("0.1.0") replaced with centralized `version.py`
- SPA fallback route now returns correct version string
- Toast message and ThemeToggle label i18n gaps closed
- Pre-existing integration test expectations updated for health endpoint response format


---

## [1.0.0-beta] — 2026-02-14

### Added
- **Provider System** — Direct subtitle sourcing from AnimeTosho, Jimaku, OpenSubtitles, and SubDL
- **Wanted System** — Automatic detection of missing subtitles via Sonarr/Radarr integration
- **Search & Download Workflow** — End-to-end subtitle acquisition without Bazarr
- **Upgrade System** — Automatic SRT-to-ASS upgrades with configurable score delta
- **Language Profiles** — Per-series/movie target language configuration with multi-language support
- **LLM Translation** — Integrated subtitle translation via Ollama (ASS and SRT formats)
- **Glossary System** — Per-series translation glossaries for consistent terminology
- **Prompt Presets** — Customizable translation prompt templates with default preset
- **Blacklist & History** — Track downloads and block unwanted subtitle releases
- **HI Removal** — Hearing impaired marker removal from subtitles before translation
- **Embedded Subtitle Detection** — Extract and translate subtitles embedded in MKV files
- **AniDB Integration** — TVDB-to-AniDB ID mapping for better anime episode matching
- **Webhook Automation** — Sonarr/Radarr webhooks trigger scan-search-translate pipeline
- **Multi-Instance Support** — Configure multiple Sonarr/Radarr instances
- **Notification System** — Apprise-based notifications (Pushover, Discord, Telegram, etc.)
- **Onboarding Wizard** — Guided first-time setup
- **Provider Caching** — TTL-based search result caching per provider
- **Re-Translation** — Detect and re-translate files when model/prompt/language changes
- **Config Export/Import** — Backup and restore application configuration
- **Docker Multi-Arch** — Builds for linux/amd64 and linux/arm64
- **Unraid Template** — Community Applications template for Unraid
