from tui_gateway.contracts.connectors import ConnectorErrorReason

from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped


@method("connectors.catalog")
@_profile_scoped
def _(rid, _params):
    from hermes_cli.mcp_catalog import installed_servers
    from hermes_cli.pal_connectors import load_pal_connectors
    from tui_gateway.contracts.connectors import ConnectorsCatalogResult

    servers = installed_servers()
    allowed = _permission_reader()
    rows = [_catalog_row(entry, servers, allowed) for entry in load_pal_connectors()]
    return _ok(rid, ConnectorsCatalogResult(connectors=rows).model_dump(mode="json"))


def _permission_reader():
    from tools.connector_access import AccessUnreadable, held, is_gated
    try:
        allows = held()
    except AccessUnreadable:
        return lambda slug: False if is_gated(slug) else None
    return lambda slug: allows(slug) if is_gated(slug) else None


def _catalog_row(entry, servers, allowed):
    from agent.vault_backends.base import is_installed
    from hermes_cli.pal_connectors import FEATURED_CONNECTOR_IDS, ConnectionMethod
    from tools.connectors.gateway_client_id import UNAVAILABLE_MESSAGE
    from tui_gateway.contracts.connectors import ConnectorCatalogRow, ConnectorCatalogStatus

    from tui_gateway.connector_setup_guide import build_guide, derive_progress
    from tui_gateway.connector_status import catalog_status
    from tui_gateway.mcp_account_rpc import account_rows
    from tui_gateway.onepassword_connector import MISSING_CLI

    accounts = account_rows(entry.id, servers) if entry.multi_account else []
    status = catalog_status(entry, accounts, servers)
    notes = UNAVAILABLE_MESSAGE if entry.cimd and status is ConnectorCatalogStatus.needs_setup else entry.notes
    if entry.method is ConnectionMethod.SERVICE_ACCOUNT and not is_installed(entry.id):
        notes = MISSING_CLI
    return ConnectorCatalogRow(
        slug=entry.id, name=entry.name, description=entry.description, category=entry.category, icon=entry.icon,
        method=entry.method.value, verified=entry.verified, mcp_url=entry.mcp_url, source=entry.source, status=status,
        notes=notes, setup_guide=build_guide(entry), setup_progress=derive_progress(entry),
        featured=entry.id in FEATURED_CONNECTOR_IDS, multi_account=entry.multi_account, accounts=accounts,
        sign_in=entry.sign_in.value, allowed=allowed(entry.id),
    )


def _details_call(params_model, action):
    def handler(rid, params):
        from hermes_cli.shared_catalog_connectors import owner_write_scope
        from pydantic import ValidationError
        from tui_gateway import connector_details as details
        from tui_gateway.contracts.connectors import ConnectorErrorReason
        try:
            request = params_model.model_validate(params)
        except ValidationError:
            return _connector_rpc_error(rid, 4000, ConnectorErrorReason.invalid_params, "Connector parameters are invalid.")
        try:
            with owner_write_scope(request.slug):
                return _ok(rid, action(details, request).model_dump(mode="json", exclude_none=True))
        except details.DetailsRpcError as exc:
            return _connector_rpc_error(rid, exc.code, exc.reason, exc.message)
    return handler


@method("connectors.details")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import ConnectorDetailsParams
    return _details_call(ConnectorDetailsParams, lambda details, request: details.details(request.slug))(rid, params)


@method("connectors.details.policy.set")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import ConnectorDetailsPolicySetParams
    return _details_call(
        ConnectorDetailsPolicySetParams,
        lambda details, request: details.set_mode(request.slug, request.group.value, request.mode.value))(rid, params)


def _oauth_client_call(params_model, action):
    def handler(rid, params):
        from pydantic import ValidationError
        from tui_gateway import oauth_client_rpc as rpc
        try:
            request = params_model.model_validate(params)
        except ValidationError:
            return _connector_rpc_error(rid, 4000, ConnectorErrorReason.invalid_params, "slug is required.")
        try:
            with rpc.owner_scope(request.slug):
                return _ok(rid, action(rpc, request).model_dump(mode="json"))
        except rpc.OAuthClientRpcError as exc:
            return _connector_rpc_error(rid, exc.code, exc.reason, exc.message)
    return handler


@method("connectors.oauth_client.setup")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import OAuthClientSlugParams
    return _oauth_client_call(OAuthClientSlugParams, lambda rpc, request: rpc.setup(request.slug))(rid, params)


@method("connectors.oauth_client.save")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import OAuthClientSaveParams
    return _oauth_client_call(OAuthClientSaveParams, lambda rpc, request: rpc.save(request))(rid, params)


@method("connectors.oauth_client.connect")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import OAuthClientConnectParams
    return _oauth_client_call(OAuthClientConnectParams, lambda rpc, request: rpc.connect(request))(rid, params)


@method("connectors.oauth_client.remove")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import OAuthClientRemoveParams
    return _oauth_client_call(OAuthClientRemoveParams, lambda rpc, request: rpc.remove(request))(rid, params)


@method("connectors.setup.check")
@_profile_scoped
def _(rid, params):
    from pydantic import ValidationError
    from tui_gateway.connector_setup_guide import SetupCheckRpcError, run_setup_check
    from tui_gateway.contracts.connectors import ConnectorSetupCheckParams
    try:
        request = ConnectorSetupCheckParams.model_validate(params)
    except ValidationError:
        return _connector_rpc_error(rid, 4000, ConnectorErrorReason.invalid_params, "slug and values are required.")
    try:
        return _ok(rid, run_setup_check(request).model_dump(mode="json"))
    except SetupCheckRpcError as exc:
        return _connector_rpc_error(rid, exc.code, exc.reason, exc.message)


def _setup_progress_call(params_model, action):
    def handler(rid, params):
        from pydantic import ValidationError
        from tui_gateway.connector_setup_guide import SetupCheckRpcError
        from tui_gateway.contracts.connectors import ConnectorErrorReason
        try:
            request = params_model.model_validate(params)
        except ValidationError:
            return _connector_rpc_error(rid, 4000, ConnectorErrorReason.invalid_params, "Setup progress holds step ids only.")
        try:
            return _ok(rid, action(request).model_dump(mode="json"))
        except SetupCheckRpcError as exc:
            return _connector_rpc_error(rid, exc.code, exc.reason, exc.message)
    return handler


@method("connectors.setup.progress.get")
@_profile_scoped
def _(rid, params):
    from tui_gateway.connector_setup_guide import get_setup_progress
    from tui_gateway.contracts.connectors import SetupProgressGetParams
    return _setup_progress_call(SetupProgressGetParams, get_setup_progress)(rid, params)


@method("connectors.setup.progress.set")
@_profile_scoped
def _(rid, params):
    from tui_gateway.connector_setup_guide import set_setup_progress
    from tui_gateway.contracts.connectors import SetupProgressSetParams
    return _setup_progress_call(SetupProgressSetParams, set_setup_progress)(rid, params)


def _discord_call(params_model, action):
    def handler(rid, params):
        from hermes_cli.shared_catalog_connectors import owner_write_scope
        from pydantic import ValidationError
        from tui_gateway import discord_connector as discord
        try:
            request = params_model.model_validate(params)
        except ValidationError:
            return _connector_rpc_error(rid, 4000, ConnectorErrorReason.invalid_params, "Discord parameters are invalid.")
        try:
            with owner_write_scope(discord.SLUG):
                return _ok(rid, action(discord, request).model_dump(mode="json"))
        except discord.DiscordRpcError as exc:
            return _connector_rpc_error(rid, exc.code, exc.reason, exc.message)
    return handler


@method("connectors.discord.token")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import DiscordTokenParams
    return _discord_call(DiscordTokenParams, lambda discord, request: discord.save_token(request.item))(rid, params)


@method("connectors.discord.guilds")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.common import ProfileParams
    return _discord_call(ProfileParams, lambda discord, _request: discord.guilds())(rid, params)


@method("connectors.discord.save")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import DiscordSaveParams
    return _discord_call(DiscordSaveParams, lambda discord, request: discord.save(request.guild_ids, request.read_only))(
        rid, params)


def _onepassword_call(params_model, action):
    def handler(rid, params):
        from pydantic import ValidationError
        from tui_gateway import onepassword_connector as onepassword
        from tui_gateway.contracts.connectors import ConnectorErrorReason
        try:
            request = params_model.model_validate(params)
        except ValidationError:
            return _connector_rpc_error(rid, 4000, ConnectorErrorReason.invalid_params, "1Password parameters are invalid.")
        try:
            return _ok(rid, action(onepassword, request).model_dump(mode="json"))
        except onepassword.OnePasswordRpcError as exc:
            return _connector_rpc_error(rid, exc.code, exc.reason, exc.message)
    return handler


@method("connectors.onepassword.status")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.common import ProfileParams
    return _onepassword_call(ProfileParams, lambda onepassword, _request: onepassword.status())(rid, params)


@method("connectors.onepassword.connect")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import OnePasswordConnectParams
    reply = _onepassword_call(OnePasswordConnectParams, lambda onepassword, request: onepassword.connect(request.token))(
        rid, params)
    if "result" in reply:
        _allow_for_this_bot(["onepassword"])
    return reply


@method("connectors.onepassword.disconnect")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.common import ProfileParams
    return _onepassword_call(ProfileParams, lambda onepassword, _request: onepassword.disconnect())(rid, params)


def _google_ads_call(params_model, action):
    def handler(rid, params):
        from hermes_cli.shared_catalog_connectors import owner_write_scope
        from pydantic import ValidationError
        from tui_gateway import google_ads_connector as ads
        try:
            request = params_model.model_validate(params)
        except ValidationError:
            return _connector_rpc_error(rid, 4000, ConnectorErrorReason.invalid_params, "Google Ads parameters are invalid.")
        try:
            with owner_write_scope(ads.SLUG):
                return _ok(rid, action(ads, request).model_dump(mode="json"))
        except ads.GoogleAdsRpcError as exc:
            return _connector_rpc_error(rid, exc.code, exc.reason, exc.message)
    return handler


@method("connectors.google_ads.status")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.common import ProfileParams
    return _google_ads_call(ProfileParams, lambda ads, _request: ads.status())(rid, params)


@method("connectors.google_ads.save")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.connectors import GoogleAdsSaveParams
    return _google_ads_call(GoogleAdsSaveParams, lambda ads, request: ads.save(request.login_customer_id))(rid, params)


@method("connectors.google_ads.verify")
@_profile_scoped
def _(rid, params):
    from tui_gateway.contracts.common import ProfileParams
    return _google_ads_call(ProfileParams, lambda ads, _request: ads.verify())(rid, params)


def register(server):
    bind_module(globals(), server, skip=("_",))
    server._LONG_HANDLERS = server._LONG_HANDLERS | _registry.names()
