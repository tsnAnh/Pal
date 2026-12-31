extension ConnectApp {
    public var isOnePassword: Bool {
        if case .catalog(let entry) = source { entry.method == .serviceAccount } else { false }
    }

    public var cardDescription: String {
        if isOnePassword { return String(localized: "Web sign-in and API keys", table: "OnePassword") }
        return switch source {
        case .catalog(let entry): entry.description.isEmpty ? summary : entry.description
        case .googleWorkspace: GoogleWorkspaceCatalog.summary
        case .custom: String(localized: "Custom connector")
        case .mcp: summary
        }
    }
}
