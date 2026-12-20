"""Tests for hermes-api-server toolset and API server tool availability."""

class TestApiServerPlatformConfig:

    def test_default_api_server_includes_terminal_toolset(self):
        """Regression #49622: a tool registered into the 'terminal' toolset after
        discovery that is NOT in the hermes-api-server composite must not drop
        'terminal' from the api_server platform. Its static membership
        (terminal, process) IS in the composite, so it must stay enabled."""
        from tools.registry import discover_builtin_tools
        from tools.toolsets import _get_platform_tools
        discover_builtin_tools()
        assert "terminal" in _get_platform_tools({}, "api_server")
