"""Pull request status of one chat, read with the bot's own GitHub login.

- ``links``: the pull requests a chat's assistant messages mention.
- ``github``: one pull request and its checks as GitHub answers them, mapped to wire dicts.
- ``board``: the per-process cache, the live refresher and the change notice.
"""

from tui_gateway.pr_status.board import Board, GithubNotConnected, get_board

__all__ = ["Board", "GithubNotConnected", "get_board"]
