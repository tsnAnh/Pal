from __future__ import annotations

import asyncio
from functools import partial

from gateway.session_runtime_workers import tracked_write
from persistence.core.errors import AuthorityRefusal


async def prepare_local_head(authority, store, ref, live, first, prepared):
    if first['request_id'].startswith('hosted:'):
        from gateway.session_hosted_transport import check_remote_hosted_admission
        if not await asyncio.to_thread(check_remote_hosted_admission, authority, ref, first):
            service = getattr(authority, 'hosted_room_service', None)
            if service is None:
                raise AuthorityRefusal('permission_denied')
            await asyncio.to_thread(service.check_admission, ref, first)
        # Cancellation may advance the FIFO while the source owner is awaited;
        # the successor must earn its own reauthorization, not inherit this one.
        current = await store.aio.admissions.get(admission_id=first['admission_id'])
        if current is None or current.status != 'queued':
            return False
    if 'local_automation_v1' in first['payload']:
        from gateway.session_automation import check_local_automation
        check_local_automation(authority, ref, first)
    else:
        from gateway.session_operator import check_local_input
        check_local_input(authority, ref, first)
    # Editor MCP schema drift re-freezes here, at this admission's start (a turn boundary),
    # once the head is authorized: a refused head spawns no server and commits no change.
    from gateway.session_local_mcp import refreeze_editor_mcp
    await refreeze_editor_mcp(authority, ref, live)
    # The first real turn reopens a finalized row (#85303): mounts are reads, and
    # SessionStore would route a stamped row as stale onto a FRESH session. A write: off-loop,
    # tracked so retirement and the shutdown close gate count it.
    from gateway.session_local_recovery import reopen_local_session
    from gateway.session_completion_notes import reopens_at_claim
    from gateway.session_cron import refuses_input
    # A note leaves a closed row closed; so does input a scheduled job's session is about to
    # refuse: a finished run would look unfinished, its Inbox item no longer continuable.
    if not refuses_input(authority, ref, prepared) and reopens_at_claim(authority, ref, prepared):
        await tracked_write(authority, partial(reopen_local_session, authority, ref), runner=store.aio.call)
    return True
