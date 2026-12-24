# Black box recording format (version 1)

The native Pal app (iPhone, iPad, Mac) keeps the last two minutes of what it received, drew and was touched, so a bug that shows no error can be replayed. This file is the contract for the JSON form. Code: `Packages/PalKit/Sources/PalBlackBox`, `BlackBoxSnapshot`.

## Privacy

- Chat text is a length only (`{"length": 42}`). The text itself lives in memory for the mark rules and is never encoded, printed or logged (`MaskedText`).
- Never recorded: tokens, passwords, secure-form and connection-card content, attachments, tool arguments and results, and any chat with another bot (bot messages and bot threads).
- A message sent with only a file, or whose text carries an `@file:` or `@image:` line, records no `send` event and no file name or path; a user row that carries an attachment records no text; text from another bot (a bot stamp, with or without a display kind) records no text.
- A text arrival and the row that draws it are compared in one form (`BlackBoxText`): media and file lines are taken out of a reply first, as the row does; an owner line or row that carries an image or an `@file:` line records no text on either side.
- Server event names are an allow-list (`BlackBox.serverEvents`); anything else is dropped. Ids are cut to 64 characters of `A-Za-z0-9:_.-`.
- The file is `pal-blackbox.json` in the app's caches directory. It is written when the app leaves the foreground and every 5 s while events are arriving (so a crash loses at most the last 5 s), never sent anywhere in this version.

## Limits

| Limit | Value | When exceeded |
|---|---|---|
| Window | 120 000 ms | older events expire |
| Events | 1 500 | oldest dropped (`stats.evicted`) |
| Encoded size | 262 144 bytes (estimate, checked against the real file) | oldest dropped |
| Memory, text included | 1 048 576 bytes | oldest dropped |
| Text kept in memory | 4 000 characters per text, longer text keeps its length only | |
| Time per event | 2 000 µs | half the buffer dropped; 3 in a row pause recording for 10 s (`stats.pauses`, `stats.skipped`) |

Recording never throws, never blocks (a busy buffer skips the event) and never waits on disk.

## File

```json
{
  "version": 1,
  "platform": "iOS",
  "capturedAt": 1800000000,
  "durationMs": 5000,
  "limits": {"windowMs": 120000, "maxEvents": 1500, "maxEncodedBytes": 262144, "maxMemoryBytes": 1048576, "maxPlainCharacters": 4000, "eventBudgetMicros": 2000, "strikesToPause": 3, "pauseMs": 10000},
  "stats": {"evicted": 0, "overruns": 0, "pauses": 0, "skipped": 0},
  "baseline": {"connection": "live", "rows": [], "sends": []},
  "entries": [
    {"t": 100, "event": {"tap": {"input": "composer"}}},
    {"t": 4200, "event": {"connection": {"state": "live"}}},
    {"t": 4300, "event": {"server": {"name": "message.complete", "key": "seq:7", "text": {"length": 42}}}}
  ],
  "marks": [{"kind": "inputTapNoFocus", "at": 100, "key": "composer"}]
}
```

- `version`: integer. A reader refuses a version above the one it knows (`BlackBoxSnapshot.DecodeError.unsupportedVersion`). Fields are only added within a version; removing or renaming one bumps it.
- `baseline`: the state in force just before the oldest kept entry, so a rule that depends on earlier events gives the same answer after those events are dropped (by age, the event or byte cap, or an overrun). `connection` is the last connection state, `focus` the input that had the keyboard (absent: none), `rows` the last 64 rows on screen that had text (`key`, `kind`, text length) and `sends` the last 32 sent texts (`key`, text length). `coveredFromMs` is present once anything was dropped: the time of the last dropped entry. A file without `baseline` is read as an empty one.
- `capturedAt`: seconds since 1970. `t` and `durationMs`: milliseconds since the app process started recording; `durationMs` is the time of the last moment seen, which bounds what the marks can judge.
- `entries`: oldest first, each `{t, event}`. `event` is an object with one key naming the kind.

| Event key | Fields | Recorded when |
|---|---|---|
| `server` | `name`, `key?` (`seq:<n>`), `text?` | a gateway event for the open chat arrives (a chat no screen is watching records no server, connection or page events). `text` only for `message.interim`, `message.complete` and `input.absorbed` from the owner |
| `send` | `key` (submission id), `text` | the owner sends a message |
| `connection` | `state`: `live`, `attaching`, `resyncing`, `detached` | the chat connection changes |
| `page` | `cause`: `open`, `reconnect`, `resync`, `refresh`, `older`; `rows`; `trace?` | a chat page is loaded into the timeline, including after a reconnect and when an expired older-page cursor resets the list to the newest page (`resync`) |
| `row` | `change`: `drawn`, `changed`, `removed`; `key`; `kind`: `user`, `assistant`, `clarify`, `clarifyAnswered`, `approval`; `submission?`; `text?` | the list handed to the screen gains, changes or loses a row. Streaming rows carry no text until they finish |
| `tap` | `input?` (`composer`) | a tap lands on a text input |
| `focus` | `input?`; absent means no input has the keyboard | an input gains or loses keyboard focus |
| `fault` | `trace`, `reason` | the gateway client records a fault; `trace` is the id `diag.report` and the Diagnostics screen show |

## Marks

`marks` are derived from `entries` by `BlackBoxMarks.analyze` and stored for convenience. A reader can recompute them (`BlackBoxSnapshot.replayedMarks()`). The in-memory text lets the app also catch same-length changes; a replayed file compares lengths only.

| Mark | Meaning | Rule (defaults) |
|---|---|---|
| `rowVanished` | a row was removed and nothing took its place | removed with no `drawn` of the same key or submission within 1 500 ms, while the connection was `live` and no `open`, `reconnect` or `resync` page landed within 1 500 ms. Approval cards are removed by design and skipped |
| `textDrawnLate` | text arrived but was drawn late; `detailMs` is the lag | `server` text, then a `row` with the same text, more than 2 000 ms later |
| `textNeverDrawn` | text arrived and no row showed it | no such row, and the recording continued at least 2 000 ms after the arrival |
| `sentTextChanged` | a sent message came back with other text | a `user` row with the submission id of a `send` and different text |
| `inputTapNoFocus` | a tap on an input that did not take focus | `tap` on an input that was not focused, with no `focus` for it within 1 000 ms, and the recording continued that long |

An event too close to the end of the recording to be judged gets no mark. A removal within 1 500 ms after `baseline.coveredFromMs` gets none either, because its replacement may have been dropped; state the rules read from earlier events (connection, focus, rows on screen, sent texts) comes from `baseline`. A text arrival or send whose draw or row was dropped is simply not compared; that can miss a mark, never add one.

## Crashes and freezes (`crash`)

An optional top-level `crash` object records how the previous run ended. Added within version 1, so a reader that ignores unknown fields still reads the file, and a file without it is read as before. Code: `BlackBoxCrash`, `BlackBoxCrashIngest`, `Packages/PalKit/Sources/PalCrash`.

Capture is KSCrash (MIT), installed at launch, writing only to the app's own caches directory; nothing is sent anywhere. When the next launch finds a pending report, `BlackBoxCrashIngest` copies the previous run's `pal-blackbox.json` and the crash into `pal-blackbox-crash.json` (same directory, same form, `crash` set), then discards the report. The live file is never changed by this, so a failed capture leaves it readable. If the save fails the report stays and the next launch tries again. The recording is attached only when it was written during the crashed run (`capturedAt` is not before `crash.processStartedAt`); otherwise `entries` is empty. Only the newest pending report is kept. `BlackBoxStore.loadCrashed()` reads the file and `clearCrashed()` removes it.

```json
"crash": {
  "kind": "crash",
  "occurredAt": 1800000100,
  "processStartedAt": 1800000000,
  "cause": {"signal": "SIGTRAP", "machException": "EXC_BREAKPOINT", "reason": "Swift/ContiguousArrayBuffer.swift:695: Fatal error: Index out of range", "reasonLength": 71},
  "environment": {"appVersion": "1.0", "appBuild": "260101.1200", "os": "iOS", "osVersion": "26.1", "machine": "iPhone17,1", "foreground": true, "secondsSinceLaunch": 14.0, "memoryFootprintBytes": 123456789},
  "threadCount": 18,
  "threads": [{"index": 0, "crashed": true, "frames": [{"address": "0x1a0005d78", "image": 0, "offset": "0x161d78", "symbol": "$ss17_assertionFailure..."}]}],
  "images": [{"name": "libswiftCore.dylib", "uuid": "00000000-0000-0000-0000-000000000000", "base": "0x19fea4000"}]
}
```

- `kind`: `crash`, `freeze` or `termination`; a reader treats an unknown value as `unknown`. A `freeze` has `freezeMs` and `recovered` (the main thread answered again; false means the app was still blocked when it was last seen, usually force-quit). Freezes under 2 000 ms are not recorded. A `termination` is only a system kill for `memory_limit`, `memory_pressure`, `thermal` or `cpu` (`cause.termination`); an unexplained kill, an upgrade or a reboot is not a crash.
- `cause.reason` is kept only for a Swift runtime message or an exception named `NSRangeException`, `NSInvalidArgumentException`, `NSInternalInconsistencyException` or `NSGenericException`, after quoted text, secret-looking words and runs of 24 or more token characters are replaced and the text is cut to 200 characters. Otherwise only `reasonLength` is kept.
- `threads`: the crashed (or blocked) thread first with up to 128 frames, others up to 24 frames, at most 40 threads (`threadCount` is the real count, `framesOmitted` the frames cut). `frames[].image` indexes `images`, which lists only images a kept frame falls in, by file name without its path. `offset` is the frame's address minus its image's `base`. `symbol` is the name when the binary has one.
- Unnamed frames: system frameworks are named, but Pal's own code is stripped in a Release or TestFlight build, so its frames have an `image` and `offset` and no `symbol` (3 to 5 per report in the phone trial). To name them, take the dSYM whose UUID equals `images[frame.image].uuid` and run `atos -arch arm64 -o <dSYM>/Contents/Resources/DWARF/Pal -l <image base> <frame address>`. Checked on a stripped Release build of the Mac app: the saved UUID matched the dSYM and the frames resolved to the trigger's function and line.
- `cause.reason` for a Swift runtime trap: a Debug build keeps the message ("Fatal error: Index out of range"); an optimised Release build, TestFlight included, leaves no message in the trap, so the trap has a signal and exception type, a stack and no reason (checked on a stripped Release Mac build and in the phone trial). An uncaught Objective-C exception on iPhone has its name and reason; on Mac, AppKit aborts first and only the stack and SIGABRT remain.
- Not kept from the report: memory contents, registers, the `user` section, the device hash, install and executable paths, dispatch queue names. Chat text is never in the crash object.
