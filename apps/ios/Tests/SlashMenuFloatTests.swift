#if os(macOS)
import AppKit
import PalChat
import Testing

@testable import Pal

@MainActor
@Suite("Slash menu floats", .serialized)
struct SlashMenuFloatTests {
    private struct ListPlacement: Equatable {
        var insetBottom: CGFloat
        var offset: CGFloat
        var contentHeight: CGFloat
        var viewportHeight: CGFloat
    }

    private nonisolated static let skills = (1...12).map {
        SlashItem(command: "/skill-\($0)", description: "Does thing number \($0) for you", usage: 20 - $0)
    }

    private func placement(_ host: MacChatBenchHost) throws -> ListPlacement {
        let scrollView = try #require(host.transcriptScrollView)
        let document = try #require(scrollView.documentView)
        return ListPlacement(
            insetBottom: scrollView.contentInsets.bottom,
            offset: scrollView.contentView.bounds.origin.y,
            contentHeight: document.frame.height,
            viewportHeight: scrollView.contentView.bounds.height
        )
    }

    private func isShown(_ identifier: String, in host: MacChatBenchHost) -> Bool {
        func walk(_ node: Any) -> Bool {
            guard let object = node as? NSObject else { return false }
            if object.responds(to: Selector(("accessibilityIdentifier"))),
               object.value(forKey: "accessibilityIdentifier") as? String == identifier {
                return true
            }
            guard object.responds(to: Selector(("accessibilityChildren"))),
                  let children = object.value(forKey: "accessibilityChildren") as? [Any] else { return false }
            return children.contains(where: walk)
        }
        return walk(host.view)
    }

    @Test("opening the menu changes neither the list's content inset nor its offset nor its height")
    func floatsOverTheList() async throws {
        let base = try MacChatBenchSession.environment()
        let links = base.model.links
        await links.slashSkills.refresh(bot: base.model.openedBot.name) { Self.skills }
        let model = ChatModel(bot: base.model.openedBot, links: links, roster: base.model.roster)
        #expect(model.slashItems == Self.skills)

        let session = MacChatBenchSession(environment: MacChatBenchEnvironment(model: model), streamingTail: false)
        defer { session.close() }
        NSApplication.shared.accessibilitySetValue(true as NSNumber, forAttribute: NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface"))
        defer { NSApplication.shared.accessibilitySetValue(false as NSNumber, forAttribute: NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")) }
        session.host.settleAtNewest(maxFrames: MacChatBench.settleFrames)

        let closed = try placement(session.host)
        #expect(closed.insetBottom > 0)
        #expect(!isShown("slashPicker", in: session.host))

        session.draft.text = "/"
        for _ in 0..<30 { session.host.settle() }
        #expect(isShown("slashPicker", in: session.host))
        #expect(try placement(session.host) == closed)

        session.draft.text = "/skill:"
        for _ in 0..<30 { session.host.settle() }
        #expect(isShown("slashPicker", in: session.host))
        #expect(try placement(session.host) == closed)

        session.draft.text = "/skill:zzz"
        for _ in 0..<30 { session.host.settle() }
        #expect(isShown("slashPickerEmpty", in: session.host))
        #expect(try placement(session.host) == closed)
    }
}
#endif
