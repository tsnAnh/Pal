---
name: verify-cron-occurrences
description: "Model-check the cron scheduler's restart-safe dispatch (tick advance, pending_slot stamp, fire claim, crash restore) with TLA+ and TLC. Use when a change touches the cron dispatch and claim code (jobs, occurrences, missed_runs, scheduler_tick, scheduler_gateway_gate, scheduler) or before you claim that a recurring job fires exactly once."
---

# Verify cron occurrences

This skill checks one promise of `cron/AGENTS.md`. Every occurrence of a recurring job is accounted for, across ticks, crashes, restarts, and a second ticker on the same store. The check is a TLA+ model that TLC explores exhaustively within fixed bounds. A pass covers the model and its bounds, not the whole scheduler.

## Run it

```
python .agents/skills/verify-cron-occurrences/scripts/verify.py
```

Needs Java 11 or newer and the repo's Python (`--help` lists the flags and the TLC jar override). About 30 seconds. Exit code 0 means every result matches `coverage.json`, including the findings that are expected to fail; a `CODE` line (`DRIFT`, `FACT`, `MISSING`, `DUPLICATE`) or `REPLAY error` means the model may no longer describe the code.

To tell a bug from a modeling error, replay the counterexample against the real code, one step per model action. If a step cannot happen, the model is wrong. Fix the model from the code, never from the result. If every step can happen, you found a bug. Report it with the counterexample. Do not weaken a property or a model to make it pass, and do not change product code unless asked.

## Known findings

F-D (`finding_silent_collapse`): the claim re-anchors `next_run_at` past a due slot and books nothing. The code says "no catch-up queue is needed" in `cron/scheduler_tick.py`, which reads as design, but `cron/AGENTS.md` says "Never drop a slot silently". The owner decides which is the bug.

## The check can fail

Each mutant runs under the `envelope` assumptions with one step of the code removed. Each row names the edit to the real code that the mutant mirrors.

| Mutant | Real-code edit | Counterexample |
|---|---|---|
| `mutant_no_stamp` | Drop `pending_slot=pending_slot_stamp(...)` from the `scan.persist(...)` call in `_evaluate_due_job`. | A tick's scan fast-forwards `next_run_at` with no stamp, and the gateway dies. After the restart nothing is due and nothing ran (`NoSilentLoss`). |
| `mutant_claim_keeps_stamp` | Delete `job.pop("pending_slot", None)` in `claim_job_for_fire`. | The gateway stamps slot 1, queues, claims, and dies mid-run. The second ticker restores the leftover stamp, dispatches slot 1, and claims it. Slot 1 runs twice (`AtMostOnce`). |
| `mutant_no_advance` | Remove the `_advance_or_drop_recurring(...)` call from `_tick_admitted`. | The gateway queues slot 1 without advancing. The next tick sees slot 1 due again and queues a second dispatch. Both claim in turn (`AtMostOnce`). |
| `mutant_restore_ignores_lease` | Remove the live-claim early return from `unclaimed_pending_slot`. | The second ticker restores the gateway's live stamp while the gateway's dispatch is queued. The gateway claims and dies, and the second ticker claims the same slot (`AtMostOnce`). |

The three `witness_*` runs must find a violation. They show that a scan restores an orphaned stamp, that the lost-claim branch of `claim_job_for_fire` runs, and that `_submit_with_guard` refuses an already-running job. The `envelope` pass is therefore not vacuous.

Sync commit: 48058f84b39fc81de234f815c2be9a480196933f

## Model limits

- Grace. The default grace is half a period, clamped to 120 s through 2 h. The model covers jobs whose grace is below one period, which means a period of 4 minutes or more. A scan that sees an occurrence in its own slot may find it stale or fresh, and one a full slot late is stale (`StaleAfter = 1`). For shorter periods, or a larger `grace_minutes`, a fresh scan can be a period or more late and the tick drops the slots in between with no booking. That is F-D2. It is replayed and not modeled.
- A process is dead exactly when it has crashed and not restarted, which is what `_claim_owner_is_dead` proves for an owner on the same host. A claim stays live while its owner process lives. Cross-host owners and an explicit `HERMES_MACHINE_ID` are not modeled.
- The second ticker stands for another gateway on the store, or for `hermes cron tick`. A headless tick refuses agent jobs while no ready gateway exists, so a second ticker that runs a job after the gateway died stands for a `no_agent` job or another gateway.
- `MarkJobRun` clears the store and the running-set entry in one step. The real code releases the entry a few statements later. The model releases the tick lock at `SubmitWithGuard`. A synchronous `hermes cron tick` holds it longer.

## Not covered

- One-shot jobs, and manual or extra fires (`cron/extra_fire.py`).
- The grace arithmetic in `cron/missed_runs.py` beyond "stale or fresh".
- The executions ledger and `completed_occurrence`.
- The 30 s degraded mode of `_jobs_lock`, and unwritable-store paths (`store_health`).
- External providers, `fire_due`, profile multiplexing, the executor, the restart-safe external worker, and delivery.
- Callee semantics that the model assumes, such as `compute_next_run`, `load_jobs`, `save_jobs` and `create_execution`.
- The replay drives the store and gate functions only, not the scheduler or its executor.

## When a change touches covered code

1. Run the script before you change anything, then after. A `CODE` line names what moved.
2. Read the diff from the sync commit above with `git diff <sync commit> -- <file>` for each flagged file. Decide whether the change has no effect on the model, whether a model step is no longer one indivisible step in the code, or whether the promise changed on purpose. If the model must change, edit it from the code and add a mutant for any new step that protects a property.
3. Move the sync commit only after you confirm that the verification describes the code at the new commit, with `verify.py --record --sync <commit>`. Never run it to silence a `DRIFT` you did not read.
4. For changes that skipped this skill, use `/maintain-formal-verification-skill`.
