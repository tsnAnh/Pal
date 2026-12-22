extension ConnectApp {
    public var cardDescription: String {
        switch source {
        case .catalog(let entry): entry.description.isEmpty ? summary : entry.description
        case .googleWorkspace: GoogleWorkspaceCatalog.summary
        case .custom: String(localized: "Custom connector")
        case .mcp: summary
        }
    }
}
