"""A minimal port-binding platform plugin: the port-binder that is not a default-listener mirror, which
multiplex serves at ``/p/<profile>/`` with one adapter per profile."""

import contextlib
from pathlib import Path

from gateway.config import Platform
from gateway.platform_registry import PlatformEntry, platform_registry

NAME = "porthook"

_SOURCE = '''
from aiohttp import web

from gateway.config import Platform
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.shared_ingress import bind_listener


class PortHookAdapter(BasePlatformAdapter):
    serves_profile_prefix = True

    def __init__(self, config):
        super().__init__(config, Platform("porthook"))
        self._runner = None

    async def connect(self, *, is_reconnect=False):
        app = web.Application()
        extra = self.config.extra
        self._runner = await bind_listener(
            self, app, extra.get("host", "127.0.0.1"), int(extra.get("port", 0)), "/porthook")
        self._mark_connected()
        return True

    async def disconnect(self):
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        self._mark_disconnected()

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        return SendResult(success=True)

    async def get_chat_info(self, chat_id):
        return {"name": chat_id, "type": "webhook"}


def register(ctx):
    ctx.register_platform(name="porthook", label="Port hook", adapter_factory=PortHookAdapter,
                          check_fn=lambda: True, is_connected=lambda cfg: True, listen_port=("port", 8647))
'''


def install(home: Path) -> None:
    """Install the plugin into *home*; its config.yaml must list it under ``plugins.enabled``."""
    plugin = Path(home) / "plugins" / NAME
    plugin.mkdir(parents=True)
    (plugin / "plugin.yaml").write_text(f"name: {NAME}\nkind: platform\n", encoding="utf-8")
    (plugin / "__init__.py").write_text(_SOURCE, encoding="utf-8")


@contextlib.contextmanager
def registered():
    """The plugin's port-binding trait in this process's registry; yields its ``Platform``."""
    platform_registry.register(PlatformEntry(
        name=NAME, label="Port hook", adapter_factory=lambda cfg: None, check_fn=lambda: True,
        listen_port=("port", 8647)))
    try:
        yield Platform(NAME)
    finally:
        platform_registry.unregister(NAME)
