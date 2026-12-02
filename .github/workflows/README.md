# GitHub Actions workflows

Three workflows, all on GitHub-hosted runners. `python.yml` (named CI) holds one job graph: `changes` → `ios-test-suite` (iOS Simulator, macOS, PalKit, PalDesign in parallel), alongside `ios-guards`, plus `python` (lint) and `tests` (every Python suite under `tests/`, in the slices `scripts/ci/python_test_slices.py` defines), all gathered by the `ci` aggregator. The YAML is the source of truth.

| Workflow | Runs on | Starts on | Check name |
|---|---|---|---|
| `python.yml` | `ubuntu-latest`, `xcode-27` | every pull request, push to `main` | `changes`, `ios-guards`, `python`, `ios-test` (the aggregator of `ios-test-suite`, only when `apps/ios/**`, `scripts/ci/swift_test.py` or this workflow changed; it fails when `ios-guards` fails), `ci` |
| `faker-kit-checks.yml` | `ubuntu-latest` | every pull request | `kit` |

- `python`: `python scripts/check` (guards, pinned ruff, code-health ratchet); `tests`: `scripts/run_tests.sh tests --slice I/N`
  for each of the `N` slices in `scripts/ci/python_test_slices.py` (the `changes` job emits the matrix; the slice partition is
  computed from the checkout and the committed `tests/ci/slice_weights.json`, so every file runs in exactly one slice).
  `tests/docker`, `tests/e2e` and `tests/integration` need infrastructure no hosted job provides; they are declared with
  their reason in `NOT_RUN` there, and `tests/ci/test_python_test_slices.py` fails when any other test file runs in no slice.
  `tests/ci/known_failures.json` lists tests red on `main` with their root cause: `--known-failures` lets those fail,
  fails any other failure, and fails when a listed test passes again (delete its entry). Never add to it.
- `ios-test-suite`: one `xcode-27` job per suite, each `xcodebuild build-for-testing` then `test-without-building` so a PR
  pays for one build. `ios-simulator` and `macos` run the app's `PalTests` unit bundle (`-only-testing:PalTests`,
  parallel testing off, one simulator booted by `scripts/ci/swift_test.py simulator`); `paldesign` runs through xcodebuild on macOS; `palkit` runs `swift test` with `SWT_EXPERIMENTAL_MAXIMUM_PARALLELIZATION_WIDTH=4` (unbounded parallelism starves the runner: tests that take 50 ms elsewhere took 13 s and five timing tests failed, and `--no-parallel` stalled on `ClarifyFormSessionTests` until its rig started the chat session it waits for) and is read from its log and exit code. `PalUITests` stay out: they need a launched gateway and belong to `verify-ios`. The xcodebuild runs
  have a per-test time allowance (120 s default, 600 s cap), `swift test` is bounded by its 25-minute step; nothing retries. Every xcodebuild build reads and writes Xcode's
  content-addressed compile cache (`COMPILATION_CACHE_CAS_PATH`, restored from the latest cache of the week, saved on
  pushes to `main`), which needs the fixed `-derivedDataPath` the jobs pass.
- `ios-test`: the check to require for `apps/ios` changes. It is green when no iOS path changed (nothing ran), and
  otherwise when `ios-guards` and the `ios-simulator`, `palkit` and `paldesign` suites passed. The `macos` suite is
  advisory (`continue-on-error`) and reports in the job summary without gating: `MacChatScrollLivelockTests/growingComposerWhileChasingTheNewestEdge`
  still ends away from the newest row in about one session in ten when the pinned chat's `LazyVStack` content height flips by a few hundred points
  and the bottom anchor and the repair write fight over the offset (a layout fault in the app, not wall-clock timing). `scripts/ci/swift_test.py report` reads each
  `.xcresult`, prints the per-suite table in the job summary and fails on any new failure (the xcodebuild step itself never gates: a known-red test makes it exit non-zero, so the report is the verdict), a run with zero tests, or a
  failure without a named test. A failed run uploads its result files as the `test-results-<suite>` artifact for 7 days.
- `apps/ios/.swift-test-baseline.json`: tests already red on `main`, per suite, each with its cause. They run and
  show in the summary as known red but do not fail the check. Never add to it; delete an entry when its test is fixed
  (the report warns when a listed test passes).
- `kit`: `scripts/link-skills.sh --check .`.

Composite actions used: `.github/actions/setup-pm`, `.github/actions/retry`.
