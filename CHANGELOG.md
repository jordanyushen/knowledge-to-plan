# Changelog

## Unreleased

- Add optional Outlook calendar integration (`scripts/outlook_sync.py`, `build_course.py --outlook-ics`, and an optional sidebar export panel in the offline web app supporting Outlook-compatible ICS and conflict-checked Microsoft Graph sync).
- Add `schema_version: 2` authoring format binding answers, distractors, `misconception` tags, and `taught_in` locators; compute `numeric_choice` items via safe AST evaluator `safe_calc.py` and deterministically shuffle/balance options via `compile_items.py`.
- Add source-grounded evidence card checks (`check_evidence.py`) and concept prerequisite graph checks / goal-map derivation (`check_concepts.py`).
- Add deterministic pedagogy lints for explanation mismatches, taught-before-tested violations, missing practice solutions, quiz-time mismatches, cognitive level distribution, implausible distractors, hype wording, unsourced numbers, and assessment concentration.
- Add isolated R1–R4 review packet generation (`make_review_packets.py`) and mandatory quality gating (`quality_gate.py` + `build_course.py --quality-gate` / explicit `--draft` banner).
- Add tiered questions (`practice_pool` wrong-answer variants and `review_pull` daily reviews) plus collapsible practice solutions and evidence citations in the offline web app without altering threshold completion metrics.
- Add `evals/quality-bench/` negative/positive regression suite and `evals/run_quality_bench.py`.
- Record task-level estimate evidence and bind reproducible budgets to the final plan.
- Gate complete-course delivery on unchanged independent constraints, scoped budget,
  mapped outcomes, and unresolved teaching risks; preserve the legacy draft builder.
- Add stable 1–5-lesson batches, full-plan merge checks and input fingerprints.
- Separate structure checks, teaching risk reports, confirmed content findings and
  unverified learner outcomes; add a scoped long-course evaluation.
- Fix translated activity labels, long goals/navigation, narrow metrics and empty progress visibility.
- Clarify missing-archive rebuild instructions and host-dependent capabilities.
- Remove the obsolete tracked install archive; distribute packages separately from source.

## 0.2.0 — 2026-11-04

- Adopt MIT for original code, instructions and original examples.
- Declare tzdata and distinguish a missing timezone database from a key lookup failure.
- Quarantine future/invalid records without discarding backups or advancing progress.
- Preserve legacy undated passes and explain their unknown completion dates.
- Restore focus after tab/question navigation and improve small-text contrast.
- Allow progress backup round-trips beyond the former fixed 10 MiB import limit.
- Add fixed-source forward evaluations and retain original outputs and corrections.
- Record informal feedback from a familiar learner without claiming novice timing or learning effectiveness.
- Distribute new install ZIPs through GitHub Release attachments; recreate them in CI and check committed metadata.
- Clarify that review_of contains earlier integer day numbers, not lesson IDs.
- Add reproducible release packaging and complete manifest/ZIP/checksum checks.
- Rebuild checked-in examples in a temporary copy to catch stale generated files.
- Add Python/Node CI, including Windows with package-provided IANA timezone data.
- Add Linux Chromium regressions for desktop and 390px viewports under HTTP and
  `file://`, with failure reports, traces, videos and screenshots.
- Keep formal licensing as a release gate; local integrity checks may explicitly
  identify an unlicensed artifact as not ready for release.

## 2026-11-02

- Package the offline learning dashboard skill and its approved baseline.
- Add checked STEM content fields, native MathML, embedded SVG and an example.
