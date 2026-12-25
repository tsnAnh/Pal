"""A ``/goal resume`` Desktop sends through ``slash.exec`` is Hermes-written text: its admission carries the machine marker.
The goal the person typed (the kickoff) and the next typed message do not."""
import pytest

from tests.gateway import test_local_moa_routing as moa
from tests.gateway.test_local_moa_routing import _call, _create, _rows, _settled, _submit

owner = moa.owner


async def _send(connection, sid, command):
    directive = await _call(connection, 'slash.exec', session_id=sid, command=command)
    assert directive['type'] == 'send', directive
    return directive


@pytest.mark.asyncio
async def test_slash_exec_goal_resume_is_admitted_as_a_machine_turn_and_the_kickoff_is_not(owner):
    authority, connection, cwd = owner
    sid = _create(authority, connection, cwd, 'gui')
    await _call(connection, 'session.resume', session_id=sid)

    kickoff = await _send(connection, sid, '/goal ship the beta')
    await _submit(connection, sid, 'kickoff', kickoff['message'])
    await _settled(authority, sid, 1)
    await _call(connection, 'slash.exec', session_id=sid, command='/goal pause')
    resume = await _send(connection, sid, '/goal resume')
    assert resume['display'] == '/goal resume' and resume['message'] != '/goal resume'
    await _submit(connection, sid, 'resume', resume['message'])
    await _settled(authority, sid, 2)
    await _submit(connection, sid, 'typed', 'please book slot 4')
    await _settled(authority, sid, 3)

    rows = {row['request_id']: row for row in _rows(authority, sid)}
    assert rows['resume']['payload']['display_v1']['machine_turn'] is True
    assert 'machine_turn' not in (rows['kickoff']['payload'].get('display_v1') or {})
    assert 'machine_turn' not in (rows['typed']['payload'].get('display_v1') or {})
