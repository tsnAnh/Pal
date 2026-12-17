"""Private provenance for already-authorized operator input.

Operator access is profile-local, not account linking or a change of authorship.
It never claims unowned legacy history: that still requires the native migration
path. Only SessionAuthority.submit writes this envelope after authorization;
public submission parameters cannot supply it.
"""
from gateway.owner_identity import same_owner
from persistence.core.errors import AuthorityRefusal

# Fields ``SessionAuthority.submit`` commits for a local session's input; producers commit their own envelope.
LOCAL_INPUT_FIELDS = frozenset({'text', 'attachments_v1', 'finite', 'unattended', 'hermes_launched', 'surface_v1', 'display_v1',
                                'cli_turn_v1', 'kanban_card_v1'})


def is_viewer_input(row):
    """A row a session viewer submitted through ``session.submit`` (a client's own prompt), not a producer
    admission: ``local_automation_v1`` (plugin injection, delegation completions, process and watch notices,
    /loop, heartbeat), a hosted-room task (``hosted:`` request id) or any other envelope."""
    return (not str(row['request_id']).startswith('hosted:')
            and {'text'} <= set(row['payload']) <= LOCAL_INPUT_FIELDS | {'local_operator_v1'})


_PLAIN_MESSAGE_FIELDS = frozenset({'text', 'attachments_v1', 'surface_v1', 'local_operator_v1'})


def typed_words(row):
    """The text of a plain message a viewer typed, ``None`` for any other admission: only such words can order a
    send (hidden, spoken, command-line, card, unattended and finite submits cannot)."""
    if not is_viewer_input(row) or not set(row['payload']) <= _PLAIN_MESSAGE_FIELDS:
        return None
    surface = row['payload'].get('surface_v1') or {}
    if surface.get('surface') == 'voice-live' or surface.get('voice_turn'):
        return None
    return row['payload']['text'] if isinstance(row['payload']['text'], str) else None


def check_local_input(authority, ref, row, *, source=None):
    payload = row['payload']
    allowed = set(LOCAL_INPUT_FIELDS)
    if 'local_operator_v1' in payload:
        allowed.add('local_operator_v1')
        if payload['local_operator_v1'] != {
                'profile_id': authority.profile_id, 'session_id': ref.session_id,
                'principal_id': row['principal_id']}:
            raise AuthorityRefusal('permission_denied')
    else:
        source = source or authority.sessions[ref.session_id].source
        if not same_owner(source.user_id, row['principal_id']):  # the rule submit() stamped by
            raise AuthorityRefusal('permission_denied')
    if not {'text'} <= set(payload) <= allowed:
        raise AuthorityRefusal('permission_denied')


def native_typed_words(row, event):
    """The words an owner typed on a messaging platform (Slack, Telegram, ...). Like ``typed_words`` they can only
    order a send on a turn the owner's own bot runs: ``tools.send_rules`` checks that where the order is spent."""
    envelope = row['payload'].get('native_text_v1')
    if envelope is None or envelope.get('automation') or event.carries_member_content:
        return None
    event.stamp_typed_text()
    return event.typed_message()
