from gateway.session_legacy_bridge import Verb, action_scope, bridged


VERBS = {
    'cron.manage': Verb(action_scope({'list', 'history', 'history_output', 'schedule_preview'}, {'add', 'remove', 'pause', 'resume', 'run'})),
    'cron.offers.list': Verb('session:read', owner_scoped=True),
    'cron.offers.accept': Verb('session:control', owner_scoped=True),
    'cron.offers.dismiss': Verb('session:control', owner_scoped=True),
    'cron.offers.set_enabled': Verb('session:control', owner_scoped=True),
}


def handlers(connection):
    return bridged(connection, VERBS)
