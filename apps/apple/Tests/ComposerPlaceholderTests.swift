#if !os(macOS)
import SwiftUI
import Testing
import UIKit

@testable import Pal

@MainActor
private final class DraftBox {
    var text = ""
    var selection: TextSelection?
    var focused = false
}

@MainActor
struct ComposerPlaceholderTests {
    private func mount() throws -> (box: DraftBox, view: ComposerUITextView) {
        let box = DraftBox()
        let field = ComposerTextField(
            text: Binding(get: { box.text }, set: { box.text = $0 }),
            selection: Binding(get: { box.selection }, set: { box.selection = $0 }),
            isFocused: Binding(get: { box.focused }, set: { box.focused = $0 }),
            bots: ComposerBots(), placeholder: "Message", lineLimit: 1...5, onKey: { _ in false }, onSubmit: {}
        )
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 390, height: 200))
        let host = UIHostingController(rootView: field)
        window.rootViewController = host
        window.makeKeyAndVisible()
        host.view.frame = window.bounds
        host.view.layoutIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        let view = try #require(Self.find(in: host.view))
        return (box, view)
    }

    private static func find(in view: UIView) -> ComposerUITextView? {
        if let field = view as? ComposerUITextView { return field }
        return view.subviews.lazy.compactMap { find(in: $0) }.first
    }

    @Test func typingHidesThePlaceholderAndClearingShowsItAgain() throws {
        let (_, view) = try mount()
        #expect(view.placeholderLabel.isHidden == false)
        view.insertText("a")
        #expect(view.placeholderLabel.isHidden)
        view.deleteBackward()
        #expect(view.placeholderLabel.isHidden == false)
    }
}
#endif
