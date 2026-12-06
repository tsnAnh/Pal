# Bot roster

After sign-in the user sees their bots on the home screen: pinned bots as hero avatars, the rest as rows with avatar, name, preview and a live activity state.

## Sub-features

`roster-list`, `roster-search`, `roster-live-activity`, `roster-offline`, `roster-pin`, `roster-primary`, `roster-context-menu`, `roster-rooms`, `roster-glass`, `roster-hidden`, `roster-unread`, `roster-attention`, `roster-parity-seed`.

## How to get to it (user POV)

Sign in; the roster is the home screen.

## Driving it with verify-ios

Drive `BotChatE2ETests`, `HomeE2ETests`, `SeededRosterE2ETests` and `RosterLiveE2ETests` for the sub-feature at hand. Parity-seed classes need `VERIFY_IOS_SEED=parity $S/launch`; live-activity and offline classes need `drive-control`, which always uses the default two-bot gateway.

## Gotchas

- Row state is the accessibility value (`idle`, `working`, `needs-input`, `offline`, `attention`), not the label. Assert the value.
- Hero avatars reuse the `botRow-<name>` identifier; which bots are pinned depends on the seed, so check the screenshot.
- `drive-control` starts its own gateway, so do not expect `doctor` to match the launch backend's pid while it runs.
- Live-activity tests hold an external client open; confirm no `gateway_client.py` process remains after `drive-control`.
