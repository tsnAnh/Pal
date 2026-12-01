from __future__ import annotations

import json
import time

from persistence.authority.admissions import SettledResultPrune
from persistence.authority.vocabulary import RETRY_HORIZON_S, STEERING
from persistence.core.errors import AuthorityRefusal

from ..conversation._store.terminal import ADMISSION_PREFIX, RESULT_PREFIX

__all__ = ["prune_settled_results", "prune_settled_results_in", "result_expired"]

_STAMP_SQL = ("UPDATE session_admissions SET settled_at=? WHERE seq IN ("
              "SELECT seq FROM session_admissions WHERE status='terminal' AND settled_at IS NULL LIMIT ?)")

_EXPIRED_SQL = ("SELECT a.admission_id FROM session_admissions a WHERE a.status='terminal' "
                "AND COALESCE(a.outcome,'')!=? AND a.settled_at<? "
                "AND EXISTS (SELECT 1 FROM state_meta m WHERE m.key=?||a.admission_id) "
                "ORDER BY a.settled_at, a.seq LIMIT ?")


def _bounds(batch, budget_s) -> tuple[int, float]:
    if type(batch) is not int or batch < 1 or not isinstance(budget_s, (int, float)) or isinstance(budget_s, bool) or not 0 <= budget_s < 60:
        raise AuthorityRefusal('invalid_params')
    return batch, float(budget_s)


def prune_settled_results_in(conn, *, now: float, batch: int, budget_s: float) -> SettledResultPrune:
    deadline = time.monotonic() + budget_s
    stamped = conn.execute(_STAMP_SQL, (now, batch)).rowcount
    expired = [row[0] for row in conn.execute(_EXPIRED_SQL, (STEERING, now - RETRY_HORIZON_S, RESULT_PREFIX, batch))]
    pruned = 0
    for admission_id in expired:
        conn.execute('DELETE FROM state_meta WHERE key=?', (RESULT_PREFIX + admission_id,))
        pruned += 1
        if time.monotonic() >= deadline:
            break
    return SettledResultPrune(stamped=stamped, pruned=pruned, more=batch in (stamped, len(expired)) or pruned < len(expired))


def prune_settled_results(holder, *, batch: int, now: float | None, budget_s: float) -> SettledResultPrune:
    batch, budget_s = _bounds(batch, budget_s)
    stamp = time.time() if now is None else float(now)
    return holder._execute_write(lambda conn: prune_settled_results_in(conn, now=stamp, batch=batch, budget_s=budget_s))


def result_expired(holder, *, admission_id: str, now: float | None) -> bool:
    clock = time.time() if now is None else float(now)
    with holder._read_ctx() as conn:
        row = conn.execute('SELECT status, outcome, settled_at FROM session_admissions WHERE admission_id=?',
                           (admission_id,)).fetchone()
        if row is None:
            tombstone = conn.execute('SELECT value FROM state_meta WHERE key=?', (ADMISSION_PREFIX + admission_id,)).fetchone()
            row = json.loads(tombstone[0]) if tombstone else None
        if (row is None or row['status'] != 'terminal' or row['outcome'] == STEERING
                or row['settled_at'] is None or row['settled_at'] >= clock - RETRY_HORIZON_S):
            return False
        return conn.execute('SELECT 1 FROM state_meta WHERE key=?', (RESULT_PREFIX + admission_id,)).fetchone() is None
