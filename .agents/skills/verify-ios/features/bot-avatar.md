# Bot avatar

Each bot has a generated avatar in the roster, the pinned hero row and the chat header, animated by mood.

## Sub-features

`avatar-render`, `avatar-mood`, `avatar-parity`, `avatar-tone`, `avatar-pointer-look`, `avatar-surfaces` (no shipped UI test; judge from other features' screenshots).

## How to get to it (user POV)

Sign in and look at the avatars on the roster and in the chat header.

## Driving it with verify-ios

Host suites (`avatar-parity`, `avatar-tone`, `avatar-pointer-look`): `$S/swift-test PalDesign`, exit 0. Render and mood: drive the roster and live-activity suites in `apps/apple/UITests/` (`BotChatE2ETests`, `RosterLiveE2ETests`), then read the screenshots and run.mov. The UI tests assert only row existence; the visual judgment is yours.

## Gotchas

- A simulator screenshot is a still frame; blink and gaze need run.mov or the host motion suite.
- Reduced-motion behavior is covered only by `ReduceMotionTests`; the simulator setting is off by default.
- Regenerating parity fixtures (`apps/apple/Tools/avatar-parity/regenerate.sh`) changes committed test data; this skill never runs it.
- Pinned bots depend on the seed, so read the screenshot.
