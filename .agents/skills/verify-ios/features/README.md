# Pal iOS verification map

User-facing behavior of the Pal iOS app (`apps/apple`, bundle `dev.tsnanh.pal`), one file per feature; read the SKILL.md first, then drive the matching feature file.

## Proof and skip reporting

- A proof needs verdict=PASS in verdict.txt, with video, screenshots, fake-llm-requests.jsonl and sandbox-db-messages.txt from the drive's evidence dir.
- A test that the harness reports as skipped is a failure of the proof, not a pass.
- Report an unreachable sub-feature with the command tried and the unmet precondition. Do not claim it verified through a different path.
- Record the feature ID with every artifact (use `--label <feature-id>`).

## Feature entry contract

Each feature file starts with an H1 title and one paragraph. It then uses exactly four H2 sections in this order: `Sub-features`, `How to get to it (user POV)`, `Driving it with verify-ios`, `Gotchas`.
