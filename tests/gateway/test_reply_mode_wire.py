import pytest

from gateway.session_authorities import owner_scope
from tests.gateway import test_bot_roster_fleet

fleet = test_bot_roster_fleet.fleet


def _rows(result):
    return {row['name']: row for row in result['profiles']}


async def _modes(fleet, active='alpha'):
    desktop = fleet.connect('default', scope='host')
    rows = _rows(await fleet.call(desktop, 'profiles.list', profile=active, include_sessions=False))
    return {name: row['reply_mode'] for name, row in rows.items()}


async def _configure(fleet, **params):
    return await fleet.call(fleet.connect('default', scope='host'), 'profiles.configure', name='alpha', profile='alpha', **params)


async def _refused(fleet, **params):
    connection = fleet.connect('default', scope='host')
    with owner_scope(connection.authority):
        return await connection.dispatch({'id': 1, 'method': 'profiles.configure',
                                          'params': {'name': 'alpha', 'profile': 'alpha', **params}})


@pytest.mark.asyncio
async def test_a_bot_that_never_chose_a_mode_lists_short(fleet):
    assert set((await _modes(fleet)).values()) == {'short'}


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['short', 'normal', 'detailed'])
async def test_a_configured_mode_is_listed_for_that_bot_only(fleet, mode):
    result = await _configure(fleet, reply_mode=mode)
    assert result['applied'] == {'reply_mode': True}
    modes = await _modes(fleet, active='alpha')
    assert modes['alpha'] == mode
    assert {modes[name] for name in modes if name != 'alpha'} == {'short'}
    assert (await _modes(fleet, active='beta'))['alpha'] == mode


@pytest.mark.asyncio
@pytest.mark.parametrize('value', ['verbose', 'Detailed', '', 3, ['short']])
async def test_an_unknown_mode_is_refused_and_nothing_is_written(fleet, value):
    await _configure(fleet, reply_mode='normal')
    refusal = await _refused(fleet, reply_mode=value)
    assert refusal['error']['code'] == 4001, refusal
    assert (await _modes(fleet))['alpha'] == 'normal'


@pytest.mark.asyncio
@pytest.mark.parametrize('content', ['reply_mode: verbose\n', 'reply_mode: [detailed]\n', 'reply_mode:\n'])
async def test_a_saved_value_that_cannot_be_read_lists_short(fleet, content):
    (fleet.homes['alpha'] / 'profile.yaml').write_text(content, encoding='utf-8')
    assert (await _modes(fleet))['alpha'] == 'short'

