extension TimelineEntryWire {
    public static let agentReactionAuthor = "agent"

    public var agentReaction: String? {
        guard role == .user else { return nil }
        let stored = displayMetadata?["reactions"]?.arrayValue ?? []
        return stored
            .first { $0["author"]?.stringValue == Self.agentReactionAuthor }?["emoji"]?.stringValue
            .flatMap { $0.isEmpty ? nil : $0 }
    }
}
