"""The desktop's Appearance switches, as the AGENT experiences them.

Each of these toggles decides whether a tool is in the model's schema at all,
so the contract under test is end to end: a real ``config.yaml`` in a temp
``HERMES_HOME``, read through the real config loader, answering a real
``check_fn``. Mocking the loader here would test nothing that matters — the
whole failure this guards against was a value that never reached the config.
"""

import textwrap

from hermes_constants import get_hermes_home
from tools.react_to_message_tool import check_react_requirements


def _display_config(**flags: bool) -> None:
    home = get_hermes_home()
    home.mkdir(parents=True, exist_ok=True)
    body = "".join(f"  {name}: {str(on).lower()}\n" for name, on in flags.items())
    (home / "config.yaml").write_text(textwrap.dedent("display:\n") + body)


def test_reactions_are_opt_in_and_follow_the_users_switch():
    assert check_react_requirements() is False

    _display_config(message_reactions=True)
    assert check_react_requirements() is True

    _display_config(message_reactions=False)
    assert check_react_requirements() is False
