"""Generation-bound projection/control of the existing blocking approval queue.

Outbound-send and consent approvals and clarify prompts share the existing native waiters.
Secret/sudo prompts remain native; no response is published or journaled here.
"""
from copy import deepcopy
import time

from gateway.session_prompt_hooks import PromptTable
from gateway.session_secure_form import SecureFormStore
from persistence.core.errors import AuthorityRefusal
from approval.gate import list_gateway_approvals, offered_choices, resolve_gateway_approval
from tools.connectors.effects import redact_effect


def _stamps(created_at, deadline_at):
    """A prompt with a deadline carries when it opened and when it ends; one with none carries neither."""
    return {} if deadline_at is None else {'created_at': created_at, 'deadline_at': deadline_at}


def _remaining(prompt):
    """*prompt* with the seconds left before its original deadline, as of this snapshot."""
    if prompt.get('deadline_at') is not None:
        prompt['remaining_s'] = max(0.0, prompt['deadline_at'] - time.time())
    return prompt


class PendingControls:
    def __init__(self, events):
        self.events = events
        self.pending = PromptTable()  # a prompt leaving it is settled for observers
        self.remote_responders = {}
        self.moved: set[int] = set()  # generations whose turn left the chat and still runs: they keep their prompts
        self.forms = SecureFormStore(events, outlived=self.outlived)
        self.restored = {}  # prompt id -> generation of the restored questions an attach showed

    def settle_restored(self, session_id, generation, prompt_id=None):
        """Viewers drop restored question *prompt_id*, or each one shown for *generation* (its turn resolved)."""
        with self.events.lock:
            # A Discard can already have settled the question while its answer was being admitted.
            if prompt_id is not None and self.restored.get(prompt_id) != generation:
                return
            settled = [prompt_id] if prompt_id is not None else [
                key for key, owner in self.restored.items() if owner == generation]
            for key in settled:
                self.restored.pop(key, None)
                self.events.publish(session_id, {'prompt_id': key, 'execution_generation': generation},
                                    event_type='clarify.settled')

    def register(self, session_id, route, generation, data, *, timeout_s=None, created_at=None, deadline_at=None):
        """Publish one approval prompt; returns a copy of what viewers were sent. ``created_at`` and
        ``deadline_at`` (``gateway/session_prompt_restore.py``) let a reconnecting viewer count down from
        the original deadline."""
        from gateway.run import _redact_approval_command
        with self.events.lock:
            prompt_id = data['request_id']
            prompt = {'kind': 'approval', 'prompt_id': prompt_id,
                      'execution_generation': generation,
                      'command': _redact_approval_command(data.get('command', '')),
                      'description': _redact_approval_command(data.get('description', '')),
                      'choices': offered_choices(data)}
            if isinstance(data.get('question'), str):
                prompt['question'] = _redact_approval_command(data['question'])
            if (effect := redact_effect(data.get('effect'))) is not None:
                prompt['effect'] = effect
            for key in ('edit', 'draft', 'details', 'language', 'labels'):
                if key in data:
                    prompt[key] = deepcopy(data[key])
            if timeout_s is not None:
                prompt['timeout_s'] = timeout_s
            prompt.update(_stamps(created_at, deadline_at))
            self.pending[prompt_id] = (route, prompt)
            self.events.publish(session_id, prompt, event_type='approval.request')
            return deepcopy(prompt)

    def register_clarify(self, session_id, generation, entry, *, timeout_s=None, created_at=None, deadline_at=None):
        """Publish one clarify prompt; returns a copy of what viewers were sent (stamps as ``register``)."""
        from gateway.run import _redact_approval_command
        with self.events.lock:
            prompt = {"kind": "clarify", "prompt_id": entry.clarify_id,
                      "execution_generation": generation,
                      "question": _redact_approval_command(entry.question),
                      "choices": [_redact_approval_command(c) for c in entry.choices or []],
                      "multi_select": entry.multi_select}
            if timeout_s is not None:
                prompt["timeout_s"] = timeout_s
            prompt.update(_stamps(created_at, deadline_at))
            self.pending[entry.clarify_id] = (entry, prompt)
            self.events.publish(session_id, prompt, event_type="clarify.request")
            return deepcopy(prompt)

    def waiting_kinds(self):
        """Kinds of the prompts still parked on the user, without pruning or publishing (the
        teammate-wait strip polls this from another bot's chat; ``snapshot`` stays the viewer's)."""
        with self.events.lock:
            return sorted({prompt['kind'] for prompt_id, (route, prompt) in self.pending.items()
                           if prompt_id in self.remote_responders or (
                               not route.event.is_set() if prompt['kind'] == 'clarify' else
                               any(p['request_id'] == prompt_id for p in list_gateway_approvals(route)))})

    def outlived(self, prompt_generation, generation):
        """Whether a prompt's turn is over, seen from *generation*. A turn that left the chat runs beside the
        chat's own, so neither says anything about the other's prompts."""
        return prompt_generation != generation and not {prompt_generation, generation} & self.moved

    def snapshot(self, session_id, generation):
        with self.events.lock:
            self.forms.snapshot(session_id, generation)
            for prompt_id, (route, prompt) in list(self.pending.items()):
                active = (prompt_id in self.remote_responders or
                          (not route.event.is_set() if prompt['kind'] == 'clarify' else
                           any(p['request_id'] == prompt_id for p in list_gateway_approvals(route))))
                if not active or self.outlived(prompt['execution_generation'], generation):
                    del self.pending[prompt_id]
                    self.remote_responders.pop(prompt_id, None)
                    self.events.publish(session_id, {'prompt_id': prompt_id,
                        'execution_generation': prompt['execution_generation']}, event_type=prompt['kind'] + '.settled')
            return tuple(_remaining(deepcopy(prompt)) for _, prompt in self.pending.values())

    def respond(self, session_id, generation, prompt_id, response, *, kind="approval", approver=False):
        with self.events.lock:
            self.snapshot(session_id, generation)
            entry = self.pending.get(prompt_id)
            if entry is None:
                return {'status': 'already_resolved', 'prompt_id': prompt_id}
            route, prompt = entry
            if prompt['kind'] != kind:
                raise AuthorityRefusal('invalid_params')
            if prompt_id in self.remote_responders:
                field = 'answer' if kind == 'clarify' else 'choice'
                if (not isinstance(response, dict) or set(response) != {field}
                        or not isinstance(response[field], str) or len(response[field]) > 16384
                        or (kind == 'approval' and response[field] not in prompt['choices'])):
                    raise AuthorityRefusal('invalid_params')
                self.remote_responders[prompt_id](kind, prompt_id, response[field])
                del self.remote_responders[prompt_id]
                del self.pending[prompt_id]
                self.events.publish(session_id, {'prompt_id': prompt_id, 'execution_generation': generation},
                                    event_type=kind + '.settled')
                return {'status': 'resolved', 'prompt_id': prompt_id}
            if kind == 'clarify':
                from approval.clarify_gateway import SKIPPED, note_responder, resolve_gateway_clarify
                from tools.owner_decisions import LIVE_APPROVER, LOCAL_VIEWER
                if (not isinstance(response, dict) or set(response) != {'answer'}
                        or not isinstance(response['answer'], str)):
                    raise AuthorityRefusal('invalid_params')
                note_responder(prompt_id, LOCAL_VIEWER)
                # An empty answer is the documented skip; the waiter reads a bare "" as a timeout.
                resolved = resolve_gateway_clarify(prompt_id, response['answer'] if response['answer'].strip() else SKIPPED,
                                                   responder=LIVE_APPROVER if approver else None)
                self.snapshot(session_id, generation)
                return {'status': 'resolved' if resolved else 'already_resolved', 'prompt_id': prompt_id}
            if not isinstance(response, dict) or set(response) != {'choice'} or response['choice'] not in prompt['choices']:
                raise AuthorityRefusal('invalid_params')
            # The tools lock arbitrates native taps versus attached responders;
            # an exact request ID can never consume the next FIFO approval.
            resolved = resolve_gateway_approval(route, response['choice'], request_id=prompt_id)
            self.snapshot(session_id, generation)
            return {'status': 'resolved' if resolved else 'already_resolved', 'prompt_id': prompt_id}
