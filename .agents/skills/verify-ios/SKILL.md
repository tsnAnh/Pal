---
name: verify-ios
description: Drive and prove the Pal iOS app (apps/apple, native Bot Mode client, bundle dev.tsnanh.pal) on an iOS Simulator against an isolated local Hermes gateway with a fake LLM. Use after any change under apps/apple (App/, Packages/PalKit, Packages/PalDesign, UITests/) to sign in, list bots, chat, and check avatars with real XCUITest runs, video, screenshots, and logs.
---

# verify-ios
The app is a thin client: with no gateway it only shows the sign-in form. Every run starts a sandbox gateway whose model is a local fake LLM; no real model is called. Read `features/README.md`, then the feature file you are proving.

Everything runs from the repo root; helpers are in `.agents/skills/verify-ios/scripts/` (`S=.agents/skills/verify-ios/scripts`). Do not drive an instance you did not start. Boot simulators only through `$S/sim-up`, never a literal `xcrun simctl boot` (the resource gate hook pattern-matches it).

## Launch

```
S=.agents/skills/verify-ios/scripts
VERIFY_IOS_OWNER=<your-task-slug> $S/launch
```

`launch` runs baseline, backend-up, build, sim-up and doctor, and runs `cleanup` itself if a step fails. The first backend start of a fresh `HERMES_HOME` takes several minutes. Run `$S/doctor` first whenever anything looks off.

## Drive

```
$S/drive BotChatE2ETests/test2SendStreamsReply
$S/drive SignInFlowTests
$S/drive --label roster BotChatE2ETests/test1RosterShowsBothBots
$S/drive-control RosterLiveE2ETests/test1ExternalTurnShowsWorkingThenIdleWithNewPreview
```

`drive` exits 0 only if the xcresult summary shows at least one pass, no failure and no skip (a skipped test is not a proof). Tests that need the control channel (kill and restart the gateway, external turns) run under `drive-control`, which `drive` refuses with the exact commands to run. To drive something the shipped tests do not cover, add a test to `apps/apple/UITests/` using the `E2ETestCase` helpers in `E2ESupport.swift`; do not tap by coordinates.

### Iterating

Simulator slots are shared machine-wide, so a run costs every other agent time.

- While fixing, rerun only what failed: `$S/drive --rerun-failed` reads the failures the previous `drive` recorded. Add a test only when your edit touched the code it covers.
- Run the unit's full UI suite once, after the last fix. Do not rerun the whole suite after each fix.
- Run the cross-unit regression (other features' suites) once, at the end, not per iteration. When the coordinator integrates branches it runs it again on the combined tree.
- Rebuild (`$S/build`) only after Swift edits; `doctor` reports a stale build.

Host-only package tests need no simulator or launch: `$S/swift-test PalDesign [--filter AvatarMotionTests]`.

## Evidence

Each drive writes an evidence directory (gitignored, under apps/apple Artifacts) with the video, screenshots, result summary, app log, gateway log, fake-llm-requests.jsonl, sandbox-db-messages.txt and verdict.txt.

Proof standards:

- Exercise the real user path: real sign-in through the web auth session, real taps and typing. No test-only endpoints, no setters.
- Capture the action and the state it caused, not only the last screen: the video plus at least one screenshot before and one after.
- Verify side effects outside the UI. A chat proof also shows the fake LLM received the user text (fake-llm-requests.jsonl) and the sandbox DB holds the messages (sandbox-db-messages.txt).
- The fake LLM is the only mock, at the model boundary the gateway already isolates. The gateway, the transport, the auth flow and the app are real.
- A verdict of `PASS` in verdict.txt is required. Read at least one screenshot yourself before claiming a visual result.
- Text artifacts have the sandbox password redacted. The xcresult can contain the typed throwaway password; it is valid only for the sandbox gateway that cleanup destroys. Do not paste xcresult contents into reports.

## Cleanup

Run `$S/cleanup` after every drive session, pass or fail, and after any failed attempt. It never deletes evidence. If it exits 1, fix the named problem and rerun.

Env knobs: `VERIFY_IOS_OWNER`, `VERIFY_IOS_UDID`, `VERIFY_IOS_BASE_URL` (`drive` points the app here instead of at the sandbox gateway, for example a delay proxy), `VERIFY_IOS_SEED` (`parity` or `perf`; `perf` seeds long marked Bot Chats for `ChatHistoryPagingE2ETests`, and `drive-control` forwards it too), `VERIFY_IOS_SLOT_WAIT_SECONDS`, `VERIFY_IOS_BACKEND_READY_SECONDS`, `HERMES_IOS_PYTHON` (default `<repo>/.venv/bin/python`, else the main checkout's `.venv` when run from a git worktree).
