from gateway.session_legacy_bridge import Verb, bridged


VERBS = {
    'codemode.status': Verb('session:read'),
    'codemode.set': Verb('session:control', install_wide=True),
}


def handlers(connection):
    return bridged(connection, VERBS)
