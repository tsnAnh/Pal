import Foundation
import PalConnect
import Testing

@Suite("Connected apps on a bot profile")
struct BotConnectedAppsTests {
    private func entry(_ slug: String, _ status: PalCatalogEntry.Status, category: String = "Work management") -> PalCatalogEntry {
        PalCatalogEntry(
            slug: slug, name: slug.capitalized, category: category, method: .mcpOAuth, verified: true,
            mcpURL: URL(string: "https://mcp.\(slug).com/mcp"), status: status
        )
    }

    @Test func expiredSignInsLeadAndUnconnectedAppsStayOff() {
        let catalog = ConnectCatalog.make(catalog: [
            entry("linear", .connected),
            entry("figma", .needsReconnect, category: "Design and web"),
            entry("notion", .notConnected),
            entry("github", .connected, category: "Developer tools"),
            entry("stripe", .needsSetup),
        ], mcp: [])
        let apps = catalog.botApps
        #expect(apps.first?.app.name == "Figma")
        #expect(Set(apps.dropFirst().map(\.app.name)) == ["Linear", "Github"])
        #expect(apps.map(\.health) == [.signInExpired, .connected, .connected])
        #expect(apps.first { $0.app.name == "Github" }?.line == "Developer tools")
    }

    @Test func anEmptyCatalogHasNoApps() {
        #expect(ConnectCatalog().botApps.isEmpty)
    }
}
