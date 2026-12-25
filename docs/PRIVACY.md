# Privacy Scanner

`tools/privacy_check.py` scans this repository and selected release artifacts for
accidental personal-data leaks before public release. It is a safety control, not
a proof that no sensitive data exists.

## Modes

| Mode | Purpose | Denylist | Metadata | Artifacts |
|---|---|---|---|---|
| `general` | Fast public/CI-safe scan | optional (if env set and valid) | not required | not used |
| `strict` | Owner pre-publication scan | required | required unless `--metadata-not-applicable` | not used |
| `release` | Owner release gate | required | required unless `--metadata-not-applicable` | required manifest |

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
NFC-normalized casefolded text, JSON-escaped forms, URL percent-encoded form,
and separator-swapped (`\` <-> `/`) forms. Findings are reported only as the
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

# Owner strict scan (trusted checkout, denylist outside repo)
export OSS_PRIVACY_DENYLIST=/secure/path/denylist.txt
make test-privacy-strict PRIVACY_HEAD=$(git rev-parse HEAD) PRIVACY_BASE=$(git merge-base origin/main HEAD)
unset OSS_PRIVACY_DENYLIST

# Owner release scan
export OSS_PRIVACY_DENYLIST=/secure/path/denylist.txt
make test-privacy-release \
  PRIVACY_HEAD=$(git rev-parse HEAD) \
  PRIVACY_BASE=$(git merge-base origin/main HEAD) \
  PRIVACY_ARTIFACTS_MANIFEST=/secure/path/artifacts.json
unset OSS_PRIVACY_DENYLIST
```
