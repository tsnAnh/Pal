from __future__ import annotations

import time

from hermes_state_terminal import RESULT_PREFIX
from persistence.authority.admissions import SettledResultPrune
from persistence.authority.vocabulary import RETRY_HORIZON_S, STEERING
from persistence.core.errors import AuthorityRefusal

__all__ = ["prune_settled_results"]

_STAMP_SQL = ("UPDATE session_admissions SET settled_at=? WHERE seq IN ("
              "SELECT seq FROM session_admissions WHERE status='terminal' AND settled_at IS NULL LIMIT ?)")

_EXPIRED_SQL = ("SELECT a.admission_id FROM session_admissions a WHERE a.status='terminal' "
                "AND COALESCE(a.outcome,'')!=? AND a.settled_at<? "
                "AND EXISTS (SELECT 1 FROM state_meta m WHERE m.key=?||a.admission_id) "
                "ORDER BY a.settled_at, a.seq LIMIT ?")


def prune_settled_results(db, *, batch: int, now: float | None, budget_s: float) -> SettledResultPrune:
    if (type(batch) is not int or batch < 1 or not isinstance(budget_s, (int, float)) or isinstance(budget_s, bool)
            or not 0 <= budget_s < 60):
        raise AuthorityRefusal('invalid_params')
    stamp = time.time() if now is None else float(now)

    def run(conn) -> SettledResultPrune:
        deadline = time.monotonic() + budget_s
        stamped = conn.execute(_STAMP_SQL, (stamp, batch)).rowcount
        expired = [row[0] for row in conn.execute(_EXPIRED_SQL, (STEERING, stamp - RETRY_HORIZON_S, RESULT_PREFIX, batch))]
        pruned = 0
        for admission_id in expired:
            conn.execute('DELETE FROM state_meta WHERE key=?', (RESULT_PREFIX + admission_id,))
            pruned += 1
            if time.monotonic() >= deadline:
                break
        return SettledResultPrune(stamped=stamped, pruned=pruned, more=batch in (stamped, len(expired)) or pruned < len(expired))
    return db._execute_write(run)
