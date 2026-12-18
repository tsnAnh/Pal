import Foundation
import Testing

@Suite("Connection settings cards")
struct ConnectionCardPolicyTests {
    private static let profileRoot: URL = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("App/Profile")

    private func profileSources() throws -> [(name: String, text: String)] {
        let files = try FileManager.default.contentsOfDirectory(at: Self.profileRoot, includingPropertiesForKeys: nil)
        return try files.filter { $0.pathExtension == "swift" }.map { ($0.lastPathComponent, try String(contentsOf: $0, encoding: .utf8)) }
    }

    @Test func discordPagesDrawTheSameCardAsSlack() throws {
        let sources = try profileSources()
        let discord = sources.filter { $0.name.hasPrefix("Discord") }
        #expect(discord.contains { $0.name == "DiscordConnectedView.swift" } && discord.contains { $0.name == "DiscordAccessSection.swift" })
        for (name, text) in discord {
            #expect(!text.contains("struct DiscordSection"), "\(name) must not define its own card")
            #expect(!text.contains(".palGlass("), "\(name) must draw cards with SlackGroup, the card Slack uses")
            #expect(!text.contains("strokeBorder"), "\(name) must not add a stroke by hand; SlackCard owns it")
        }
        #expect(discord.contains { $0.text.contains("SlackGroup(") })
    }

    @Test func theSharedCardCarriesTheStrokeEveryConnectionCardShows() throws {
        let setup = try #require(try profileSources().first { $0.name == "SlackSetupView.swift" })
        let card = try #require(setup.text.range(of: "struct SlackCard<Content: View>: View"))
        let body = String(setup.text[card.lowerBound...].prefix(700))
        #expect(body.contains(".strokeBorder(PalTokens.panelBorder"))
        let group = try #require(try profileSources().first { $0.name == "SlackRows.swift" })
        #expect(group.text.contains("SlackCard { content() }"))
    }
}
