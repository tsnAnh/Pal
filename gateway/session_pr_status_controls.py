from gateway.session_legacy_bridge import Verb, bridged


VERBS = {
    'pr.status.list': Verb('session:read', owner_scoped=True),
}


def handlers(connection):
    return bridged(connection, VERBS)
