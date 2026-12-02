# Pipeline: Skill Self-Improvement

This is a set of implemented skill evaluation and lifecycle tools. It is **not
yet an automatic trainer that always keeps improvements and rolls back regressions**.
It changes skill instructions/code and metadata, not model weights.

## Implemented

- `skill_registry/skill_loader.py` can run `tests/smoke_test.py` before registering
  a code skill. The normal built-in runtime currently skips smoke tests during
  boot; this is not an unconditional gate on every newly authored skill.
- `skill_registry/skill_benchmark.py` runs `tests/benchmark.py`, validates its
  score and counts, records `tests/benchmark_history.jsonl`, and reports the
  delta against the previous run. It may update capability state when a manifest
  provides that mapping. A negative delta does not automatically restore code.
- `skill_improvement/skill_notes.py` and `skill_revisions.py` retain post-use
  notes and kept-revision history.
- `skill_improvement/skill_maintenance.py` archives superseded versions and can
  retire eligible agent-owned skills based on their use history. Archives are
  hidden from discovery; repeated archival preserves existing copies.
- `skill_registry/curator.py` provides assessment, archival and explicit restore
  operations. An archived version can be restored by an operator/workflow.

A skill benchmark prints a JSON object such as
`{"score":0.8,"passed":4,"total":5}`. Scores must be finite and within 0–1;
counts must be nonnegative with passed no greater than total. Skill scripts run
as trusted local Python under the calling workflow's permissions.

## Still needed for automatic training

A complete workflow must stage a candidate separately, test it against stable
cases, compare it to the incumbent, atomically promote a passing improvement,
restore on failure, and retain an auditable decision. These pieces are not yet
wired into a standalone Agent deep-sleep worker. Do not infer that guarantee
from the existence of a benchmark or curator command.

See `docs/core_quality_review_20261201.md` for exercised behavior and limitations,
and `dev/docs/roadmap/agentic_skill_pipeline_backlog.md` for remaining design work.
