# Sublarr — Roadmap

> The current release line is **v2.0.x**. This page describes direction, not a
> commitment — items may shift, merge, or drop. The full release history lives
> in the [CHANGELOG](CHANGELOG.md).

---

## Where Sublarr stands

Search, scoring, download, *arr integration, standalone mode and the subtitle
tools are stable. Sublarr 2.0 added Subtitle Studio (create, translate and
check subtitles next to the video), scoped AI access through MCP and a choice
of translation output format.

## Guiding principles

1. **Reliability before features.** A subtitle manager must never damage a
   library. Data-integrity bugs preempt all feature work (see #156, #159).
2. **A deterministic, explainable core.** Scoring and selection stay
   rule-based and reproducible. Every automatic decision must be inspectable
   after the fact.
3. **Quality over quantity.** Prefer consolidating existing mechanisms over
   adding parallel ones. New configuration surface needs to earn its
   maintenance cost.
4. **AI assists, it never acts.** AI features explain, flag, and suggest —
   they never modify files or influence scores on their own (see
   [AI direction](#ai-direction) below).

---

## Now — 2.x

- **Speed** — faster title selection in Studio and the library on large
  libraries and low-power servers.
- **Studio workflow** — clearer handling of draft tracks versus files in the
  library, running existing repair rules on the open title, and a layout that
  keeps the line list in view.
- **Players** — document how Studio exports are picked up and rendered by
  media servers and players.
- **Translation quality** — better handling of dialogue across lines, and
  feedback from real libraries on the output format and ASS styles.

## Ongoing

- **Provider maintenance** — keep providers working as upstream sites change.
- **Performance at scale** — faster scans, leaner resource use.
- **Quality-of-life UI** — accessibility, mobile and waveform editor polish.
- **Trusted hosts** — an optional list of accepted `Host` names, to protect
  installs without a password against DNS rebinding.

---

## AI direction

AI stays a complement to a deterministic core. It explains, drafts and
suggests; you decide what changes.

### Guardrails (non-negotiable)

1. **AI reads, AI never writes.** Output is a badge, a hint, or a diff
   proposal the user applies — never an automatic file modification. (#156 is
   the standing reminder of why.)
2. **Local-first.** Ollama by default; cloud backends opt-in, routed through
   the existing cost tracker and prompt-safety layer.
3. **Advisory, never blocking.** A negative AI verdict flags, it never
   discards — the `dubtitle_verify` pattern.
4. **No chatbot.** AI results surface in existing UI patterns (badges,
   tooltips, diff views, modals).

---

Have an idea? Open a
[Discussion](https://github.com/Abrechen2/sublarr/discussions) or
[Issue](https://github.com/Abrechen2/sublarr/issues).

---

## How to Contribute

See [sublarr.de/docs/development/contributing](https://sublarr.de/docs/development/contributing/)
for how to submit features, bug reports, and pull requests.
