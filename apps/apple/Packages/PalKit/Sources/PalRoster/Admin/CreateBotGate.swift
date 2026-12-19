public enum CreateBotGate: Equatable, Sendable {
    case ready
    case creating
    case needsName
    case pickAnotherName

    public init(name: BotNameState, isCreating: Bool) {
        if isCreating {
            self = .creating
        } else {
            switch name {
            case .valid: self = .ready
            case .empty, .unchanged: self = .needsName
            case .taken, .invalid, .tooLong: self = .pickAnotherName
            }
        }
    }

    public var canCreate: Bool { self == .ready }
}
