public enum ConnectorDecision: String, Sendable, Hashable {
    case allow
    case deny
}

public enum ConnectorAnswerStatus: String, Sendable, Hashable {
    case allowed
    case denied
    case notConnected = "not_connected"
    case alreadyResolved = "already_resolved"
}

public enum ConnectorAccessWire {
    public static let capability = "connector-access-v1"
    public static let botsMethod = "connectors.access.bots"
    public static let setAllMethod = "connectors.access.bots.set_all"
    public static let getMethod = "connectors.access.get"
    public static let setMethod = "connectors.access.set"
    public static let answerMethod = "connectors.access.answer"
}
