"""Contracts over the built-in tool registry: exposure, instructional-tool shape, schema isolation."""

import re

import pytest

import tools.toolsets
from tools.registry import ToolRegistry, discover_builtin_tools, registry

INSTRUCTIONAL_TOOLS = ("skills_list", "skill_view")
PAGINATION_PARAMS = ("offset", "limit")

TLS002_BASELINE = {
    ("browser_exec", "request_handback"),
    ("browser_vault", "device"),
    ("clarify", "terminal"),
    ("close_terminal", "terminal"),
    ("cronjob_manage", "device"),
    ("cronjob_manage", "terminal"),
    ("delegate_task", "vision_analyze"),
    ("desktop_preview", "read_file"),
    ("execute_code", "patch"),
    ("execute_code", "read_file"),
    ("execute_code", "search_files"),
    ("execute_code", "terminal"),
    ("execute_code", "web_extract"),
    ("execute_code", "web_search"),
    ("execute_code", "write_file"),
    ("focus_pane", "terminal"),
    ("manage_connections", "terminal"),
    ("memory", "patch"),
    ("memory", "session_search"),
    ("memory", "skill_manage"),
    ("patch", "terminal"),
    ("read_file", "terminal"),
    ("read_file", "vision_analyze"),
    ("read_terminal", "terminal"),
    ("request_handback", "device"),
    ("search_files", "terminal"),
    ("set_theme", "terminal"),
    ("skill_manage", "memory"),
    ("skill_manage", "patch"),
    ("skill_manage", "write_file"),
    ("terminal", "patch"),
    ("terminal", "read_file"),
    ("terminal", "search_files"),
    ("terminal", "write_file"),
    ("video_analyze", "vision_analyze"),
    ("web_extract", "read_file"),
    ("write_file", "terminal"),
}


def _builtin_entries(reg: ToolRegistry):
    # Plugins register on the same singleton once model_tools is imported; their toolsets live outside TOOLSETS.
    return [e for e in reg._snapshot_entries() if getattr(e.handler, "__module__", "").startswith("tools.")]


@pytest.fixture(scope="module")
def builtin_entries():
    discover_builtin_tools()
    entries = _builtin_entries(registry)
    assert entries
    return entries


def unexposed_tools(entries, toolset_table):
    named = set()
    for key in toolset_table:
        named.update(toolsets.resolve_toolset(key, include_registry=False))
    return sorted(e.name for e in entries if e.name not in named and e.toolset not in toolset_table)


def paginated_tools(entries, names):
    wanted = set(names)
    return sorted(
        e.name
        for e in entries
        if e.name in wanted
        and any(p in (e.schema.get("parameters") or {}).get("properties", {}) for p in PAGINATION_PARAMS)
    )


def _descriptions(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description" and isinstance(value, str):
                yield value
            else:
                yield from _descriptions(value)
    elif isinstance(node, list):
        for value in node:
            yield from _descriptions(value)


def cross_toolset_mentions(entries):
    toolset_of = {e.name: e.toolset for e in entries}
    found = set()
    for entry in entries:
        text = "\n".join(_descriptions(entry.schema))
        for other, other_toolset in toolset_of.items():
            if other_toolset != entry.toolset and re.search(rf"(?<!\w){re.escape(other)}(?!\w)", text):
                found.add((entry.name, other))
    return found


def _fake_registry(*tools):
    reg = ToolRegistry()
    for name, toolset, schema_extra in tools:
        schema = {"name": name, "description": "d", "parameters": {"type": "object", "properties": {}}}
        schema.update(schema_extra)
        reg.register(name=name, toolset=toolset, schema=schema, handler=lambda args, **kw: "{}")
    return reg


def _all_entries(reg):
    return reg._snapshot_entries()


def test_every_builtin_tool_is_exposed_by_a_toolset(builtin_entries):
    assert unexposed_tools(builtin_entries, toolsets.TOOLSETS) == []


def test_unexposed_detector_flags_tool_with_no_toolset():
    reg = _fake_registry(("orphan_tool", "no_such_toolset", {}), ("web_search", "web", {}))
    assert unexposed_tools(_all_entries(reg), toolsets.TOOLSETS) == ["orphan_tool"]


def test_instructional_tools_have_no_pagination_params(builtin_entries):
    registered = {e.name for e in builtin_entries}
    assert set(INSTRUCTIONAL_TOOLS) <= registered
    assert paginated_tools(builtin_entries, INSTRUCTIONAL_TOOLS) == []


def test_pagination_detector_flags_offset_and_limit():
    schema = {"parameters": {"type": "object", "properties": {"offset": {"type": "integer"}}}}
    reg = _fake_registry(("skill_view", "skills", schema), ("skills_list", "skills", {}))
    assert paginated_tools(_all_entries(reg), INSTRUCTIONAL_TOOLS) == ["skill_view"]


def test_schema_descriptions_name_no_tool_from_another_toolset_beyond_baseline(builtin_entries):
    found = cross_toolset_mentions(builtin_entries)
    assert found - TLS002_BASELINE == set(), "new cross-toolset tool reference in a schema description"
    assert TLS002_BASELINE - found == set(), "baseline entry no longer violates; delete it from TLS002_BASELINE"


def test_cross_reference_detector_sees_nested_parameter_descriptions():
    nested = {
        "parameters": {
            "type": "object",
            "properties": {"q": {"type": "string", "description": "Prefer `web_search` for this."}},
        }
    }
    reg = _fake_registry(("browser_thing", "browser", nested), ("web_search", "web", {}), ("web_twin", "web", {}))
    assert cross_toolset_mentions(_all_entries(reg)) == {("browser_thing", "web_search")}
