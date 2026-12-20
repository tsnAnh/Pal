public enum BotNameState: Equatable, Sendable {
    public enum Refusal: Equatable, Sendable {
        case taken
        case invalid
    }

    case empty
    case unchanged
    case valid
    case taken
    case invalid
    case tooLong

    public init(creating entered: String, takenSlugs: Set<String>, refusal: Refusal? = nil) {
        self = Self.classify(BotIdentity(entered: entered), takenSlugs: takenSlugs, refusal: refusal)
    }

    public init(renaming entered: String, current: String, takenSlugs: Set<String>, refusal: Refusal? = nil) {
        let identity = BotIdentity(entered: entered)
        if identity.displayName.isEmpty {
            self = .empty
        } else if identity.displayName == current {
            self = .unchanged
        } else if identity.displayName.count > BotAdmin.maximumTitleLength {
            self = .tooLong
        } else {
            self = Self.classify(identity, takenSlugs: takenSlugs, refusal: refusal)
        }
    }

    public var isRefusal: Bool {
        switch self {
        case .taken, .invalid, .tooLong: true
        case .empty, .unchanged, .valid: false
        }
    }

    public var allowsSubmit: Bool { self == .valid }

    private static func classify(_ identity: BotIdentity, takenSlugs: Set<String>, refusal: Refusal?) -> BotNameState {
        if identity.displayName.isEmpty { return .empty }
        if !identity.isValid { return .invalid }
        if takenSlugs.contains(identity.slug) { return .taken }
        switch refusal {
        case .taken: return .taken
        case .invalid: return .invalid
        case nil: return .valid
        }
    }
}
