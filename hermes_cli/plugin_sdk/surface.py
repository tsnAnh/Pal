"""Project host-owned prompts before invoking plugin callbacks."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import fields
from inspect import Parameter
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from hermes_cli.plugin_sdk.activation import Registrar
    from hermes_sdk import Plugin, Services
    from hermes_sdk.surface import Resolver

logger = logging.getLogger("hermes_cli.plugins")


def prompt_projection(
    callback: Callable[[Mapping[str, Any]], str],
) -> Callable[[Mapping[str, object]], str]:
    """Discard private fields before the session facts cross the wire."""
    from hermes_sdk.surface import PromptSession

    def render(info: Mapping[str, object]) -> str:
        return callback(
            {
                field.name: info[field.name]
                for field in fields(PromptSession)
                if type(info.get(field.name)) is str
            }
        )

    return render


def _renderer(render: Callable[..., str], services: "Services") -> Callable[[Mapping[str, str]], str]:
    """Pass services only where the renderer asks: a parameter after the first named ``services``, or a
    second positional that is required or typed so.

    Any other optional parameter belongs to the plugin and keeps its default.
    """
    from hermes_sdk.surface import PromptSession
    from hermes_sdk.tools import _is_services_annotation, declaration

    try:
        fields = list(declaration(render).parameters.values())
    except (TypeError, ValueError):  # a builtin such as ``str`` publishes no signature
        fields = []
    positional = [f for f in fields if f.kind in (f.POSITIONAL_ONLY, f.POSITIONAL_OR_KEYWORD)]
    if any(f.name == "services" and f.kind in (f.POSITIONAL_OR_KEYWORD, f.KEYWORD_ONLY) and f not in positional[:1]
           for f in fields):
        return lambda data: render(PromptSession(**data), services=services)
    for index, field in enumerate(positional[1:], start=1):
        if field.kind == field.POSITIONAL_ONLY and field.name == "services":
            defaults = tuple(f.default for f in positional[1:index])
            if Parameter.empty not in defaults:
                return lambda data: render(PromptSession(**data), *defaults, services)
    if len(positional) > 1 and (
        positional[1].default is Parameter.empty or _is_services_annotation(positional[1].annotation)
    ):
        return lambda data: render(PromptSession(**data), services)
    return lambda data: render(PromptSession(**data))


def _env_resolver(resolve: "Resolver") -> "Resolver":
    def values(session_id: str) -> dict[str, str | None]:
        return {
            k: v
            for k, v in (resolve(session_id) or {}).items()
            if type(k) is str and (v is None or type(v) is str)
        }

    return values


def bind_surfaces(ctx: "Registrar", declaration: "Plugin", services: "Services") -> None:
    from hermes_sdk.surface import (
        ApprovalTransport,
        RedactionPatterns,
        SessionEnv,
        SystemPromptSection,
    )

    for item in declaration.surfaces:
        if isinstance(item, ApprovalTransport):
            logger.info("Approval transport %r is not used: Hermes shows its own consent prompts", item.name)
        elif isinstance(item, SystemPromptSection):
            content = (
                item.content
                if isinstance(item.content, str)
                else _renderer(item.content, services)
            )
            ctx.register_prompt_renderer(
                item.id, content, max_chars=item.max_chars
            )
        elif isinstance(item, RedactionPatterns):
            ctx.register_redaction_patterns(item.patterns)
        elif isinstance(item, SessionEnv):
            ctx.register_session_env(item.names, _env_resolver(item.resolver))
