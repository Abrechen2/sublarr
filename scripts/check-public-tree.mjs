#!/usr/bin/env node
/**
 * Public-tree guard.
 *
 * THE RULE (owner, 2026-12-05)
 *   This repository is public and carries only the product: source, public
 *   docs, workflows. Internal process files (agent instructions, specs, plans,
 *   audits, hand-overs, local notes) live in the private companion repository
 *   Sublarr-local on Forgejo. Personal data never appears in a fixture.
 *
 * WHAT FAILS
 *   1. A tracked path that matches FORBIDDEN_PATHS below — even when
 *      `.gitignore` covers it, because `git add -f` walks straight past an
 *      ignore rule, and so did a blanket `!docs/**\/*.md` re-include for months.
 *   2. A tracked text file that contains a private (RFC 1918) IPv4 address,
 *      unless the file is a test, an SVG (path data looks like addresses), or
 *      listed in PRIVATE_ADDRESS_FILES with the reason it needs one.
 *   3. A tracked text file that contains a term from the local denylist
 *      (`.public-tree-denylist`, gitignored): the real names, booking codes and
 *      networks that were replaced by synthetic data. The list itself must never
 *      be committed — it would publish exactly what it guards. Where the file is
 *      absent (CI), this part is skipped and says so.
 *
 * DENYLIST FORMAT
 *   One term per line, matched case-insensitively, at word boundaries where
 *   the term starts or ends with a letter or digit. `#` starts a comment.
 *   A line `!path` exempts one tracked file from the term check.
 *
 * USAGE
 *   node scripts/check-public-tree.mjs        exit 0 green, 1 red
 */

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** Each entry: a test on the tracked path and the reason it is not public. */
export const FORBIDDEN_PATHS = [
  { test: (p) => /(^|\/)\.claude\//.test(p), why: "agent configuration (.claude/)" },
  { test: (p) => /(^|\/)CLAUDE[^/]*\.md$/i.test(p), why: "agent instructions (CLAUDE*.md)" },
  { test: (p) => /(^|\/)AGENTS\.md$/i.test(p), why: "agent instructions (AGENTS.md)" },
  { test: (p) => /(^|\/)handovers\//.test(p), why: "hand-over notes (handovers/)" },
  { test: (p) => /(^|\/)[^/]*UEBERGABE[^/]*$/i.test(p), why: "hand-over notes (UEBERGABE*)" },
  { test: (p) => /(^|\/)PENTEST[^/]*$/i.test(p), why: "pentest notes (PENTEST*)" },
  {
    test: (p) => /(^|\/)[^/]+\.local\.[^/]+$/.test(p) && !/\.local\.test\.tsx?$/.test(p),
    why: "machine-local file (*.local.*)",
  },
  { test: (p) => /(^|\/)ROADMAP\.private\./i.test(p), why: "private roadmap" },
  { test: (p) => p.startsWith("docs/superpowers/"), why: "internal specs and plans" },
  { test: (p) => p.startsWith("docs/plans/"), why: "internal plans" },
  { test: (p) => p.startsWith("docs/specs/"), why: "internal specs" },
  { test: (p) => /^docs\/RELEASE_REVIEW[^/]*\.md$/.test(p), why: "internal release review" },
  { test: (p) => /^docs\/audit-[^/]+\//.test(p), why: "internal audit campaign" },
  { test: (p) => p.startsWith("docs/handoff/"), why: "internal hand-over" },
  { test: (p) => p === "docs/claude-md-history.md", why: "agent instruction history" },
  { test: (p) => p === "scripts/stage-rc-from-prod.sh", why: "internal RC staging against the prod host" },
  { test: (p) => p.startsWith("ClaudeDesign/"), why: "design hand-offs" },
  { test: (p) => /(^|\/)\.planning\//.test(p), why: "agent planning notes" },
  { test: (p) => /(^|\/)\.serena\//.test(p), why: "code-intelligence tool state" },
  { test: (p) => /(^|\/)\.public-tree-denylist$/.test(p), why: "the denylist itself" },
];

/** Product files that need a private address, and why. Tests and SVGs pass by kind. */
export const PRIVATE_ADDRESS_FILES = {
  "CHANGELOG.md": "release history; quotes example addresses",
  "backend/bazarr_data_mapper.py": "example address in a docstring",
  "backend/mediaserver/jellyfin.py": "placeholder URL in a help text",
  "backend/mediaserver/plex.py": "placeholder URL in a help text",
  "backend/mediaserver/shoko.py": "placeholder URL in a help text",
  "backend/proxy_auth.py": "example trusted-proxy address in a docstring",
  "backend/routes/system/health.py": "example address in a docstring",
  "backend/routes/system/support_logs.py": "the private ranges the log redaction masks",
  "docs/CUSTOM_PROVIDER_API.md": "example provider URL on a home network",
  "frontend/src/pages/Settings/SecurityTab.tsx": "placeholder subnets for the trusted-proxy field",
};

const OCTET = "(?:25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)";
const PRIVATE_V4 = new RegExp(
  `(?<![\\d.])(?:10\\.${OCTET}\\.${OCTET}\\.${OCTET}|172\\.(?:1[6-9]|2\\d|3[01])\\.${OCTET}\\.${OCTET}|192\\.168\\.${OCTET}\\.${OCTET})(?![\\d])`,
  "g"
);

function isTestFile(p) {
  return /(^|\/)(__tests__|test|tests|e2e)\//.test(p) || /\.(test|spec)\.[cm]?[jt]sx?$/.test(p);
}

/** Private addresses in `text` — none for a file that is allowed to carry them. */
export function privateAddresses(path, text) {
  if (isTestFile(path) || path.endsWith(".svg") || Object.hasOwn(PRIVATE_ADDRESS_FILES, path))
    return [];
  return [...new Set(text.match(PRIVATE_V4) ?? [])];
}

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Parses the denylist file into term matchers and exempt paths. */
export function parseDenylist(content) {
  const terms = [];
  const exempt = new Set();
  for (const raw of content.split(/\r?\n/)) {
    const line = raw.replace(/#.*$/, "").trim();
    if (!line) continue;
    if (line.startsWith("!")) {
      exempt.add(line.slice(1).trim());
      continue;
    }
    const start = /^[\p{L}\p{N}]/u.test(line) ? "(?<![\\p{L}\\p{N}])" : "";
    const end = /[\p{L}\p{N}]$/u.test(line) ? "(?![\\p{L}\\p{N}])" : "";
    terms.push({ term: line, re: new RegExp(`${start}${escape(line)}${end}`, "iu") });
  }
  return { terms, exempt };
}

/** Every violation in a set of tracked files. `read` returns text, or null for binary. */
export function findViolations(paths, read, denylist) {
  const out = [];
  for (const p of paths) {
    const rule = FORBIDDEN_PATHS.find((r) => r.test(p));
    if (rule) {
      out.push(`${p}: tracked, but ${rule.why} is Forgejo-only`);
      continue;
    }
    const text = read(p);
    if (text === null) continue;
    for (const ip of privateAddresses(p, text)) out.push(`${p}: private address ${ip}`);
    if (denylist && !denylist.exempt.has(p)) {
      for (const [i, { re }] of denylist.terms.entries()) {
        // Name the line, never the term: an output pasted anywhere must not leak it.
        if (re.test(text)) out.push(`${p}: contains the term on denylist line-entry ${i + 1}`);
      }
    }
  }
  return out;
}

/**
 * The STAGED contents, not the working tree: a file staged with personal data
 * and then cleaned on disk would otherwise pass while the commit carries it.
 * Returns the tracked paths and a reader (text, or null for binary/links).
 */
function readIndex(root) {
  const entries = execFileSync("git", ["ls-files", "-s", "-z"], {
    cwd: root,
    encoding: "utf8",
    maxBuffer: 1 << 28,
  })
    .split("\0")
    .filter(Boolean)
    .map((line) => {
      const tab = line.indexOf("\t");
      const [meta, path] = [line.slice(0, tab), line.slice(tab + 1)];
      const [mode, sha] = meta.split(" ");
      return { mode, sha, path };
    });
  const blobs = entries.filter((e) => e.mode.startsWith("100"));
  const out = execFileSync("git", ["cat-file", "--batch"], {
    cwd: root,
    input: blobs.map((e) => e.sha).join("\n") + "\n",
    maxBuffer: 2 ** 31 - 1,
  });
  const text = new Map();
  let pos = 0;
  while (pos < out.length) {
    const nl = out.indexOf(10, pos);
    const [sha, type, size] = out.subarray(pos, nl).toString().split(" ");
    if (type !== "blob") throw new Error(`git cat-file: unexpected object ${sha} (${type})`);
    const body = out.subarray(nl + 1, nl + 1 + Number(size));
    text.set(sha, body.subarray(0, 8000).includes(0) ? null : body.toString("utf8"));
    pos = nl + 1 + Number(size) + 1;
  }
  const shaOf = new Map(blobs.map((e) => [e.path, e.sha]));
  return {
    paths: entries.map((e) => e.path),
    read: (p) => (shaOf.has(p) ? text.get(shaOf.get(p)) : null),
  };
}

function main() {
  const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
  const { paths, read } = readIndex(root);
  const denyFile = join(root, ".public-tree-denylist");
  const denylist = existsSync(denyFile) ? parseDenylist(readFileSync(denyFile, "utf8")) : null;
  const violations = findViolations(paths, read, denylist);
  if (!denylist) {
    console.log("check-public-tree: no .public-tree-denylist here — the name check is skipped.");
  }
  if (violations.length > 0) {
    console.error(`check-public-tree: ${violations.length} violation(s)`);
    for (const v of violations) console.error(`  ${v}`);
    console.error(
      "Forgejo-only files belong in ../Sublarr-local; personal data is replaced by synthetic data."
    );
    process.exit(1);
  }
  console.log(`check-public-tree: ${paths.length} tracked paths, all public.`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
