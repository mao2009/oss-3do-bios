# Privacy Scanner

`tools/privacy_check.py` scans this repository and selected release artifacts for
accidental personal-data leaks before public release. It is a safety control, not
a proof that no sensitive data exists.

## Required vs optional scans (Owner ruling, Round 21)

- **Required:** the `general` scan (`make test-privacy`, part of `make test`/CI),
  plus reasonable review of the change/history for obvious personal data,
  API keys, tokens, passwords, or other secrets before publication. If such a
  contamination is actually found, publication/merge stops as usual.
- **Optional (add-on checks):** `strict` mode, `release` mode, and any
  Owner-managed denylist/metadata supply. Not running them is recorded as
  `NOT_RUN` — never reported as a PASS — and must not block merge or release.
  Their fail-closed behavior when invoked is unchanged.

## Pre-publication check scope (incident remediation)

Before publishing any public-facing text, check it for anonymous-target
identifiers and personal data, reusing `tools/privacy_check.py` rather than
adding a new framework or a repository denylist:

| Surface | Check method |
| --- | --- |
| PR title / body, Issue title / body | Export the draft text to an Owner-managed file outside the repo and pass it to `--metadata-file` in `strict` mode with the Owner-managed denylist; also edit the current text before posting |
| PR comments, reviews, review comments, Issue comments | Same export + check before submitting; do not paste verification logs or real media identifiers into comments |
| Commit messages | Covered by `commit_metadata` in `strict`/`release` scans; keep messages free of media titles, disc filenames and personal paths |
| Public CI logs and artifacts | Avoid printing real media names/paths in test output; review workflow commands and artifact manifests. `release` mode checks the manifest when run |
| Official site, external articles, cross-repo technical reports | Check the text with the same exported-metadata procedure before publication; use the approved anonymous identifiers in every repository |

Operational rules:

- `general` (`make test-privacy`) plus a reasonable review for obvious secrets
  and personal data remains mandatory; `strict`, `release` and denylist/
  metadata supply follow the Owner ruling above.
- Record unrun optional checks as `NOT_RUN`; never treat `NOT_RUN` as a PASS,
  and never stop publication solely because an optional check was not run.
- The denylist stays outside the repository (`OSS_PRIVACY_DENYLIST`, mode
  `0600`); never add a formal denylist file to a public repository.
- For incident response, scan full public history once to locate residual
  leaks; going forward, scope checks to the public diff/metadata being added.
- GitHub PR/Issue edit revisions retain previous text; correcting only the
  current body is not equivalent to deleting an edit revision. Use GitHub's
  "Delete revision from history" UI when revision removal is required.

## Modes

| Mode | Purpose | Denylist | Metadata | Artifacts |
|---|---|---|---|---|
| `general` | Fast public/CI-safe scan | optional (if env set and valid) | not required | not used |
| `strict` | Owner pre-publication scan | required | required unless `--metadata-not-applicable` | not used |
| `release` | Optional owner release check | required | required unless `--metadata-not-applicable` | required manifest |

Default mode is `general` (`make test-privacy` remains backwards compatible).

## Verdicts and exit codes

| Verdict | Exit | Meaning |
|---|---:|---|
| `GENERAL_PASS` | 0 | General scan passed (no findings). |
| `STRICT_PASS` | 0 | Strict scan passed with a real denylist. |
| `RELEASE_PRIVACY_PASS` | 0 | Release scan passed with a real denylist and manifest. |
| `DUMMY_STRICT_PASS` | 0 | Strict scan passed, but used a dummy denylist. **Not a formal PASS.** |
| `DUMMY_RELEASE_PRIVACY_PASS` | 0 | Release scan passed, but used a dummy denylist. **Not a formal PASS.** |
| `FAIL` | 1 | A forbidden pattern/term was found, or an artifact hash mismatched. |
| `INCOMPLETE` | 2 | Required input missing/unreadable (metadata/manifest/artifact), shallow repo, empty commit range, oversize blob/artifact, or missing required artifact file. |
| `CONFIGURATION_ERROR` | 3 | Bad CLI/args, bad/missing `--head`/`--base` for strict/release, denylist env unset/empty/missing/unreadable/invalid in strict/release (or invalid when set in general), denylist inside repo, bad dummy-mode combination. |
| `INPUT_ERROR` | 4 | Malformed artifacts manifest JSON/shape, artifact path is a symlink. |
| `EXECUTION_ERROR` | 5 | Git command failure or missing git object. |

`--help` exits 0; a scan exits 0 only on PASS. It never prints tracebacks with
secrets; errors are reported as fixed safe messages.

## What is scanned

### General mode
- Scans tracked git index blobs (`git ls-files -s -z` objects read via
  `git cat-file --batch` by object id). Symlink blobs are scanned as their
  link-target bytes; targets are not followed.
- Untracked files are **not** scanned (by design; do not rely on general mode
  for local scratch files).

### Strict/release mode
Requires pinned `--head` and `--base` full 40-hex SHAs. Fails closed on shallow
repos or missing objects.
- Commit metadata in `base..head`: author/committer lines and commit message body
  (`git cat-file commit`), category `commit_metadata`.
- File names: `git ls-tree -r -z --full-tree <head>` names and
  `git rev-list --objects base..head` names, category `file_name`.
- Blobs: union of head-tree blobs and `rev-list --objects` blobs, read via
  `git cat-file --batch`. Symlink blobs scanned as-is; category `blob_content`.
- Oversize blobs (> `--max-bytes`, default 32 MiB) => `INCOMPLETE`.
- Re-verifies head/base objects exist at the end.

### Metadata (strict/release)
- Each `--metadata-file` must exist and be a regular file (not a symlink); bytes
  scanned as category `metadata`. Missing/unreadable => `INCOMPLETE`.
- Strict/release require at least one metadata file or
  `--metadata-not-applicable`, otherwise `INCOMPLETE`.

### Release artifacts
- `--artifacts-manifest` JSON: `{"artifacts":[{"path":"...","sha256":"<64hex>"}]}`
- Each artifact must be a regular file, not a symlink (symlink => `INPUT_ERROR`).
- Size > `--max-bytes` => `INCOMPLETE`. Missing/unreadable => `INCOMPLETE`.
- SHA-256 mismatch => `FAIL` (`artifact_hash_mismatch` category).
- Artifact bytes scanned as category `artifact_content`.
- Empty artifact list => `INCOMPLETE`. Malformed manifest => `INPUT_ERROR`.

## Detection

### Personal absolute paths (all modes)
Detected in bytes (case-insensitive for `home`/`Users`):
- Linux: `/home/<segment>/` and bare `/home/<segment>`
- macOS: `/Users/<segment>/`
- Windows backslash: `C:\Users\<segment>\` (also repeated/JSON-escaped backslashes)
- Windows slash/mixed: `C:/Users/<segment>/` and mixed separator forms
- UNC: `\\<segment>\<segment>\`

`<segment>` is a conservative username token (1-80 bytes). Spaces are allowed
inside (not at ends). Excluded: control chars and path-forbidden chars (`/ \ :
* ? " < > |`) plus additional regex-source punctuation (`( ) [ ] { } ; , ' ` =
+`) as a known bounded false-negative tradeoff to avoid self-matching scanner
regex literals in historical blobs. Users whose names contain those excluded
characters may not be detected by the path patterns (denylist scanning can
still catch them).

### Denylist terms (strict/release; also general when env is set and valid)
The environment variable `OSS_PRIVACY_DENYLIST` names a file **outside the git
worktree** containing one term per line (UTF-8). The scanner validates: env set,
non-empty file, exists, regular file, not inside repo, UTF-8, no overlong line,
not blank-only.

For each scanned item, term matching considers: raw bytes, casefolded text,
NFC-normalized casefolded text, whitespace-collapsed text (catches phrases
wrapped across lines), JSON-escaped forms, URL percent-encoded form, and
separator-swapped (`\` <-> `/`) forms. Findings are reported only as the
category count (`denylisted_term` items), never the term/match.

## Safe output rules

Stdout/stderr/JSON contain only: verdict label, mode, head/base SHAs, counts per
category, scanned item/commit/blob counts, timestamp, tool version. They never
contain: matched text, file names, denylist contents, denylist path, denylist
hash, commit author names, or metadata contents.

JSON fields: `verdict`, `mode`, `head`, `base`, `dummy`, `counts`, `categories`,
`timestamp` (UTC ISO), `tool_version`. On error paths (including JSON write
fallbacks), counts may be zero/partial because scanning may not have completed.

## Owner denylist lifecycle

- Keep the denylist outside the repository, permissions `0600`.
- Supply it only at runtime via `OSS_PRIVACY_DENYLIST` to a **trusted, reviewed
  scanner copy**. Never provide it to PR code, never in CI, never in git, never
  as a GitHub secret value exposed to untrusted code.
- Unset the variable after the run.
- Re-run strict (or release) after any denylist change.
- Dummy-denylist runs are tests only and are never a formal PASS.

## Trust boundary

The scan target and the scanner code are different trust surfaces. Use a reviewed
scanner version (ideally from a separate trusted checkout) when scanning
untrusted changes. Do not let untrusted code influence denylist contents or
scanner execution environment.

## Limits

- No decompression/decryption claims: compressed or encrypted content is **not**
  claimed detectable.
- General mode does not scan untracked files.
- Binary/non-UTF8 names/blobs are scanned as bytes; non-UTF8 does not crash.
- Path-pattern username segment excludes brackets, parens, quotes, apostrophe,
  semicolon, comma, backtick, equals, and plus (in addition to control and
  path-forbidden chars). This is a known bounded false-negative tradeoff to
  avoid self-matching scanner regex literals in history; denylist scanning is
  the compensating control.
- Out of scope: tag/branch/ref names, replace refs, grafts, and promisor/partial
  clones (shallow/partial clones are treated as INCOMPLETE; replace objects are
  disabled for git reads).
- A PASS means no configured pattern/term was detected by this scanner; it is not
  a guarantee of absence.

## Running

```sh
# CI/public-safe (no denylist)
make test-privacy
make test-privacy-ci
```

### Formal strict run procedure (PR metadata exists, e.g. PR #6)

This is the owner-run formal procedure when public PR metadata exists (for PR #6,
public metadata exists). It is not a CI/public step and must not use untrusted code.

**Trust / checkout boundary**
- Run the scanner from a **trusted, reviewed scanner checkout** pinned to the
  reviewed scanner version (do **not** run PR code / an untrusted checkout as the
  scanner).
- The scanner reads git objects from the clone it runs in, so run it inside a
  clone that contains the target objects (ideally a separate trusted checkout of
  the target repo). The scanner checkout `HEAD` is **NOT** the scan target unless
  you intentionally set `--head` to it.
- Point `--head`/`--base` at the target repo SHAs to be reviewed (full 40-hex).

**Inputs (required)**
- `<PR_HEAD_SHA>`: full 40-hex PR head SHA (fill from `gh pr view ...` / `git rev-parse`).
- `<BASE_SHA>`: full 40-hex base SHA for the reviewed range (fill from `git merge-base ...` / `git rev-parse`).
- `<OWNER_MANAGED_METADATA>`: owner-managed export of the actual public PR
  metadata (outside the repo / owner-controlled). Pass with `--metadata-file`.
- `OSS_PRIVACY_DENYLIST`: environment variable pointing to a repo-external
  denylist file, set only for this run.

**Forbidden for PR #6 formal runs (public metadata exists)**
- `--metadata-not-applicable` is **prohibited** for PR #6 formal runs because
  public metadata exists. (CR-R19-02)
- `--dummy-denylist` is **prohibited** for formal runs (dummy runs are tests only,
  never a formal PASS).

**Command (run from the trusted scanner checkout containing the target objects):**
```sh
# Set denylist only for this run (repo-external file). Never supply to PR code/untrusted checkout.
export OSS_PRIVACY_DENYLIST=/secure/outside-repo/denylist.txt

python3 tools/privacy_check.py \
  --mode strict \
  --head <PR_HEAD_SHA> \
  --base <BASE_SHA> \
  --metadata-file <OWNER_MANAGED_METADATA> \
  --json-out /secure/owner-managed/pr6-privacy-evidence.json

rc=$?
unset OSS_PRIVACY_DENYLIST
# handle rc (see expected result below)
```

Makefile convenience target (equivalent flags; still requires the same trusted
checkout, real metadata file, and denylist env): `make test-privacy-strict`
(`PRIVACY_HEAD`, `PRIVACY_BASE`, `PRIVACY_METADATA_FILES` are the supported
variables; do not use `PRIVACY_METADATA_NOT_APPLICABLE=1` for PR #6).

**Expected result (PASS only)**
- Exit code `0` and stdout contains the success line:
  `privacy[strict]: STRICT_PASS ...`
- Any other verdict/exit code (including `DUMMY_STRICT_PASS`, `FAIL`,
  `INCOMPLETE`, `CONFIGURATION_ERROR`, `INPUT_ERROR`, `EXECUTION_ERROR`) is **not**
  a formal PASS.

**Evidence (owner-managed)**
- Record the JSON evidence written by `--json-out` to an owner-managed location.
- Evidence fields are: `verdict`, `mode`, `head`, `base`, `dummy`, `counts`,
  `categories`, `timestamp` (UTC ISO), `tool_version`.
- Evidence contains no denylist hash/content and no matched text/file names/commit
  author names/metadata contents (see safe-output rules above).

**Re-run required**
- Re-run the strict scan if `--head`, `--base`, or the metadata export changes.

### Owner release scan (example)

```sh
# Owner release scan (trusted checkout, denylist outside repo)
export OSS_PRIVACY_DENYLIST=/secure/path/denylist.txt
make test-privacy-release \
  PRIVACY_HEAD=<RELEASE_HEAD_SHA> \
  PRIVACY_BASE=<RELEASE_BASE_SHA> \
  PRIVACY_METADATA_FILES="/secure/owner-managed/metadata-export.txt" \
  PRIVACY_ARTIFACTS_MANIFEST=/secure/path/artifacts.json
unset OSS_PRIVACY_DENYLIST
```
For release mode, `--metadata-not-applicable` is only for cases where metadata
truly does not exist; if public PR metadata exists, supply `--metadata-file`
instead. `--dummy-denylist` is never a formal PASS.