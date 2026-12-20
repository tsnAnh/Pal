"""``hermes_cli.chat_launch``: what a plugin's own chat launcher calls around its client process."""
import subprocess


from hermes_cli.main import PROJECT_ROOT
from tests.fixtures.child_env import hermes_child_env


def test_exit_summary_names_the_launchers_command(tmp_path, monkeypatch, capsys):
    from hermes_cli.chat_launch import print_exit_summary
    from persistence_assembly import open_persistence, profile_scope
    from tests.fixtures.storage_seed import seed_messages, seed_session
    home = tmp_path / '.hermes'
    home.mkdir()
    monkeypatch.setenv('HERMES_HOME', str(home))
    with open_persistence(profile_scope(home=home)) as db:
        seed_session(db, '20261110_120000_abc123', 'tui', title='Demo chat')
        seed_messages(db, '20261110_120000_abc123', {'role': 'user', 'content': 'q'},
                      {'role': 'assistant', 'content': 'a'})
        seed_session(db, '20261110_120001_empty0', 'tui')

    print_exit_summary('20261110_120000_abc123', command='hermes demo')
    out = capsys.readouterr().out
    assert '  hermes demo --resume 20261110_120000_abc123\n' in out
    assert '  hermes demo -c "Demo chat"\n' in out
    assert '--tui' not in out

    print_exit_summary('20261110_120001_empty0', command='hermes demo')
    assert capsys.readouterr().out == ''


def test_hermes_command_runs_this_install_without_pythonpath(tmp_path):
    from hermes_cli.chat_launch import hermes_command
    home = tmp_path / '.hermes'
    home.mkdir()
    (home / 'config.yaml').write_text('updates:\n  check: false\n', encoding='utf-8')
    env = hermes_child_env(('PATH',), HERMES_HOME=str(home), HOME=str(tmp_path))
    child = subprocess.run(hermes_command(['--version']), env=env, cwd=str(tmp_path), capture_output=True,
                           text=True, timeout=60, check=False)
    assert child.returncode == 0, child.stderr
    assert child.stdout.startswith('Hermes Agent v')
    assert f'Install directory: {PROJECT_ROOT}\n' in child.stdout
