import Foundation
import Testing

@Suite("Mac create bot dialog policy")
struct MacCreateBotPolicyTests {
    private static let appRoot: URL = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("App")

    private func source(_ relative: String) throws -> String {
        try String(contentsOf: Self.appRoot.appendingPathComponent(relative), encoding: .utf8)
    }

    @Test func theMacModalHostNoLongerCarriesTheTemplateImport() throws {
        #expect(!(try source("Mac/MacModals.swift")).contains("templateImport"))
    }

    @Test func onlyThePreviewIsAnimatedAndShapesAreStatic() throws {
        let look = try source("CreateBotLook.swift")
        #expect(look.components(separatedBy: "BotAvatarView(").count - 1 == 1)
        #expect(look.contains("animated: false"))
        #expect(try source("Mac/MacCreateBot.swift").contains("CreateBotPreview("))
    }
}
