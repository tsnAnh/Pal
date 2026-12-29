"""Secure forms on the native session authority: the agent-side ask and the owner's ``form.submit`` / ``form.cancel``.

An entitled viewer is the one ``clarify.respond`` admits: ``session:respond``, subscribed to the session,
holding the running generation. The submit handler's values go to ``SecureFormStore.submit`` and are never
copied into a log line, event, result or exception.
"""
from functools import partial

from persistence.core.errors import AuthorityRefusal

FINITE_MESSAGE = ("This is a one-shot run with nobody to fill a form, so nothing was asked or stored. Tell the owner "
                  "what you need and ask again in the app.")


async def _entitled(authority, actor, ref, generation):
    authority.authorize(actor, ref, "session:respond")
    live = authority.sessions[ref.session_id]
    with live.event_stream.lock:
        if actor not in live.subscribers.values():
            raise AuthorityRefusal("permission_denied")
        if type(generation) is not int:
            raise AuthorityRefusal("stale_generation")

    def admit():
        if actor not in live.subscribers.values():
            raise AuthorityRefusal("permission_denied")
        from tools.send_rules import turn_order
        turn_order.void(live)
        return live.controls.forms

    return await authority.with_running_generation_async(ref.session_id, generation, admit, prompt=True)


def ask(authority, session_id, generation, spec) -> dict:
    """Agent thread: open the form for the owner and block until it settles, expires or the turn is stopped."""
    live = authority.sessions[session_id]

    def register():
        entry = live.controls.forms.register(session_id, generation, spec)
        from gateway.push_notify import Kind, waiting_on_user
        waiting_on_user(authority, session_id, entry.form_id, Kind.CLARIFY, spec.title)
        return entry

    entry = authority.with_running_generation(session_id, generation, register, prompt=True)
    return live.controls.forms.wait(entry)


async def form_submit(connection, ref, params):
    if set(params) != {"session_id", "execution_generation", "prompt_id", "values"}:
        raise AuthorityRefusal("invalid_params")
    values = params["values"]
    if not isinstance(values, dict):
        raise AuthorityRefusal("invalid_params")
    forms = await _entitled(connection.authority, connection.actor, ref, params["execution_generation"])
    return await forms.submit(ref.session_id, params["execution_generation"], params["prompt_id"], values)


async def form_cancel(connection, ref, params):
    if set(params) != {"session_id", "execution_generation", "prompt_id"}:
        raise AuthorityRefusal("invalid_params")
    forms = await _entitled(connection.authority, connection.actor, ref, params["execution_generation"])
    return forms.cancel(ref.session_id, params["execution_generation"], params["prompt_id"])


def callback_for(runner):
    """The ``agent.secure_form_callback`` of one turn. A finite viewer (`chat -q` / `-z`) and a turn with no
    native session owner have nobody to fill a form: they are told so at once rather than left to wait."""
    def callback(spec) -> dict:
        from gateway.session_finite import finite_turn_required
        owner = runner._approval_owner
        if finite_turn_required() is True or owner is None:
            return {"status": "cancelled", "form_id": "", "handles": {}, "message": FINITE_MESSAGE}
        return ask(*owner, spec)
    return callback


def handlers(connection) -> dict:
    return {"form.submit": partial(form_submit, connection), "form.cancel": partial(form_cancel, connection)}
