# Bot chat turn

The user opens a bot, types a message, and sees a working row until the whole reply lands at once; clarify questions, approvals, history paging, find, attachments and offline sends hang off the same screen.

## Sub-features

`chat-send-reply`, `chat-reply-whole`, `chat-clarify`, `chat-relaunch-midstream`, `chat-offline-queue`, `chat-dynamic-type`, `chat-reopen-bottom`, `chat-follow-new-reply`, `chat-find`, `chat-bot-thread`, `chat-attach`, `chat-history-paging`, `chat-jump-pill`, `chat-approval`, `chat-title-profile`, `chat-empty-intro`, `chat-send-errors`.

## How to get to it (user POV)

Sign in, open a bot from the roster, type in the composer and send.

## Driving it with verify-ios

Drive the classes in `apps/apple/UITests/` named for the sub-feature (`BotChatE2ETests`, `ClarifyFormFlowE2ETests`, `ChatHistoryPagingE2ETests`, `SeededChatE2ETests`, `ChatPolishShotsE2ETests`). A chat proof shows the typed message and the reply in run.mov and shots/, and the fake-LLM and DB artifacts confirm the turn reached the gateway.

## Gotchas

- Fake LLM replies are `stub-NN` words: assert on the prefix, not on real text. `SLOW` makes a turn last about 10 s; the relaunch and whole-reply tests depend on it.
- Replies are never partial on screen; `assistantBubble-streaming` is the working row.
- Bubbles match by label `CONTAINS`; use unique text such as `history-07` in long histories.
- Tests share the sandbox DB within a run; counts are valid only within one `drive-control` invocation.
- sandbox-db-messages.txt holds per-role counts, not text; read text from fake-llm-requests.jsonl.
- Seeded classes skip unless launched with `VERIFY_IOS_SEED=parity`; the default-seed tests then fail. One seed per run.
