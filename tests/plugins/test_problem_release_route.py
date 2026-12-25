"""The finished release run reaches new build with no person: the workflow's signed event -> the route -> the command."""

import asyncio
import json
import os
import shutil
import stat
from pathlib import Path

import pytest

from gateway import problem_reports
from scripts.problem_release import notify
from tests.plugins import test_problem_wake as wake
from tests.plugins.test_problem_wake import SECRET

install, bots, port, listener = wake.install, wake.bots, wake.port, wake.listener

REPO = Path(__file__).resolve().parents[2]
FIX = 'a1' * 20
RUN = 4242
HEAD = 'e5' * 20
FAKE_GH = f"""#!/bin/sh
case "$1 $2" in
  "api repos/tsnAnh/Pal/actions/runs/{RUN}") echo '{{"path": ".github/workflows/release-fix.yml", "event": "pull_request", "head_sha": "{HEAD}", "pull_requests": [], "created_at": "2026-12-25T02:28:36Z"}}' ;;
  "api repos/tsnAnh/Pal/commits/{HEAD}/pulls") echo '[{{"merged_at": "2026-12-25T02:28:34Z", "base": {{"ref": "main"}}, "head": {{"sha": "{HEAD}"}}, "merge_commit_sha": "{FIX}"}}]' ;;
  "run download") while [ "$1" != "--dir" ]; do shift; done; cp "$(dirname "$0")/release-result.json" "$2/" ;;
  *) echo "unexpected: $*" >&2; exit 9 ;;
esac
"""


def box(platform):
    return json.dumps({'version': 1, 'platform': platform, 'entries': []})


@pytest.fixture
def route(bots, monkeypatch, tmp_path):
    scripts = bots.root / 'scripts'
    scripts.mkdir(exist_ok=True)
    shutil.copy(REPO / 'scripts/problem_release/route.py', scripts / 'problem-release.py')
    (bots.root / 'webhook_subscriptions.json').write_text(json.dumps({'problem-release': {
        'secret': SECRET, 'signature': 'generic', 'script': 'problem-release.py', 'prompt': '{script_output}',
        'events': [], 'deliver': 'log', 'profile': 'default'}}))
    gh = tmp_path / 'bin' / 'gh'
    gh.parent.mkdir()
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv('PATH', f'{gh.parent}:{os.environ["PATH"]}')

    (tmp_path / 'installed').symlink_to(REPO)
    monkeypatch.setenv('PYTHONPATH', str(tmp_path / 'installed'))

    def finished(builds, failed=None, held=None):
        (gh.parent / 'release-result.json').write_text(json.dumps(
            {'fix': FIX, 'reports': [1], 'builds': builds, 'failed': failed, 'held': held}))

    return finished


def fixing_problem():
    pr = problem_reports.Problem('gateway', 'chat.made.up', 'internal', 5001)
    for number, platform in ((1, 'macOS'), (2, 'iOS')):
        problem_reports.submit(problem_reports.Report(
            key=f'made-up-{number}', sentence='made-up words', device='Test Device', app_version='1.0 (7)',
            black_box_version=1, black_box=box(platform), problem=pr))
    problem_reports.set_status(1, problem_reports.State.FIXING)


async def tell(port):
    return await asyncio.to_thread(notify.post, f'http://127.0.0.1:{port}/webhooks/problem-release', SECRET, RUN)


@pytest.mark.asyncio
async def test_a_finished_run_sets_new_build_and_tells_the_owner_with_nobody_typing(bots, listener, port, route):
    fixing_problem()
    route({'mac': '261225.1200', 'ios': '261225.1204'})
    await listener.start()
    assert await tell(port)
    assert listener.woken == ['report 1: new build']
    assert problem_reports.status(2).state == 'new_build'
    assert await tell(port)
    assert listener.woken == ['report 1: new build']


@pytest.mark.asyncio
async def test_a_failed_run_tells_the_owner_the_step_and_keeps_the_report_fixing(bots, listener, port, route):
    fixing_problem()
    route({'mac': '261225.1200'}, failed='processing')
    await listener.start()
    assert await tell(port)
    assert listener.woken == ['report 1: processing failed after one retry, still fixing']
    assert problem_reports.status(1).state == 'fixing'


@pytest.mark.asyncio
async def test_a_fix_that_was_held_back_tells_the_owner_why_and_keeps_the_report_fixing(bots, listener, port, route):
    fixing_problem()
    route({}, held='card-vanishes is error, not red, before the fix')
    await listener.start()
    assert await tell(port)
    assert listener.woken == ['report 1: not released, card-vanishes is error, not red, before the fix; still fixing']
    assert problem_reports.status(1).state == 'fixing'


@pytest.mark.asyncio
async def test_a_run_whose_result_cannot_be_read_is_told_and_changes_nothing(bots, listener, port, route):
    fixing_problem()
    await listener.start()
    assert await tell(port)
    assert len(listener.woken) == 1 and 'cannot read the release' in listener.woken[0]
    assert problem_reports.status(1).state == 'fixing'


def test_an_event_with_the_wrong_secret_is_not_taken():
    assert notify.post('http://127.0.0.1:9/webhooks/problem-release', SECRET, RUN, sleep=lambda _: None) is False
