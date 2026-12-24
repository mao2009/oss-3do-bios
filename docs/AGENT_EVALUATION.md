# Agent operations & evaluation record (CR09-14/15)

Process record for Round 10 (PR #6). This document describes how
agents were assigned and evaluated; it is not a product-quality claim.

## Worker model assignment (Round 10)

| Worker | Requested model | Actual model (session log `modelId`) | Outcome |
|---|---|---|---|
| A (CR09-03/04/05/09) | `opencode-go/beam-contributor` | `beam-contributor` | FAILED: 429 rate_limit_error, 0 turns |
| B (CR09-06/07/08) | `opencode-go/beam-contributor` | `beam-contributor` | FAILED: 429 |
| C (CR09-01/02/10/11) | `opencode-go/beam-contributor` | `beam-contributor` | FAILED: 429 |
| D (CR09-13) | `opencode-go/beam-contributor` | `beam-contributor` | FAILED: 429 |
| E (CR09-12) | `opencode-go/beam-contributor` | `beam-contributor` | FAILED: 429 |
| F (CR09-14/15) | `opencode-go/beam-contributor` | `beam-contributor` | FAILED: 429 |

Model specification itself worked this round (explicit `model`
argument, verified in session logs immediately after launch — unlike
Round 9, where omission caused silent parent-model inheritance).
The Beam quota then refused every launch at turn 0, including one
resume retry. Per round rules the Supervisor did **not** silently
substitute another model under the worker role; instead the
Supervisor implemented directly (documented deviation) and the
independent review remained a separate reviewer session.

Classification: `MODEL_ASSIGNMENT_FAILED` (429 evidence above;
workers were launched and verified, they produced no work).

## Agent Evaluator (agent-evaluator-rs)

Binary: `~/src/agent-evaluator-rs/target/release/agent-evaluator`
(local build, not vendored here).

Trusted-evidence channel established this round:

- `tools/collect_evaluation_evidence.py` executes the quality
  commands itself and writes an analyzer-report JSON
  (`{tool: kanji-quality-collector, head_sha, exit_code, findings}`).
  It never copies agent-authored claims.
- The evaluation policy sets `[evidence] trust_external_reports = true`,
  asserting the Supervisor — not the evaluated agent — controls that
  channel (the collector runs the commands). No pass was manufactured:
  the collector's exit codes come from real executions.

Result at code HEAD `a5fbaf22222a14d65569a0afee414f166826d973`:

- Evaluator termination: **EVIDENCE_REQUIRED**, net score 0.
- Analyzer evidence ingested as `observed`
  (`analyzer-0-kanji-quality-collector`, all checks exit 0), plus
  git-adapter `observed` evidence (`git-diff`, `git-head`).
- Remaining gaps are kind-level, by evaluator design: analyzer
  ingestion produces `external_observation`, not `test_result` /
  `review_result`, so the `required-tests` and
  `independent-review` hard constraints stay `UNKNOWN`, and no
  material rewards are awarded. Promoting hand-written evidence
  files via `trust_evidence_file` was deliberately not done.

Classification: `EVALUATOR_PARTIAL` — trusted channel works
end-to-end (collector → analyzer-report → observed evidence), but
the evaluator cannot currently credit test/review outcomes from
analyzer ingestion alone.

### Feedback for agent-evaluator-rs (reproduction)

1. Run the collector at a known-good HEAD; evaluate with
   `--analyzer-report` + `trust_external_reports = true`.
2. Observe: evidence state `observed` for the analyzer entry, yet
   rewards requiring `test_result`/`review_result` kinds remain 0 and
   hard constraints stay `UNKNOWN`.
3. Expected (suggested): either map analyzer findings with passing
   exit codes to attributable `test_result` evidence when the report
   declares tool + head_sha + exit_code, or document explicitly that
   analyzer ingestion can never satisfy test/review constraints.
   Also consider documenting the generated evidence-id scheme
   (`analyzer-0-<tool>`) so event authors can bind references
   without a trial run.
4. No evaluator code was modified and no policy was relaxed for this
   repository.

## Round 9 comparison

Round 9 workers silently ran the parent model (specification
omitted). Round 10 specified and verified the model, but the
provider quota refused execution (429). Both rounds' final code was
additionally covered by independent read-only review either way.

## Round 11 addendum

- Worker model assignment: **MODEL_ASSIGNMENT_FAILED** again —
  `opencode-go/beam-contributor` was specified and verified in
  session logs (`modelId=beam-contributor`, backend
  `muse-spark-1.3-contributor`), but all six launches failed at turn
  0 with 429 rate_limit_error. Supervisor implemented directly;
  worker results are not claimed.
- Collector v2 (`tools/collect_evaluation_evidence.py`): records an
  execution snapshot (HEAD, dirty flag, `git status --porcelain`
  SHA-256, untracked list, hashes of test definitions/collector/
  builder/Makefile) and separates SKIPPED (exit 2, named) from PASS.
- Feedback filed (GitHub): agent-evaluator-rs #15 (AE-F09:
  snapshot identity, skipped-required semantics, analyzer evidence
  kinds, stable evidence IDs, collector pinning); agent-enforcer-rs
  #7 (protect trusted collectors/evidence stores); BiosDevKit #57
  (generic ROM header/provenance validation contracts). No evaluator
  or enforcer code was modified here; no policy was relaxed.
