import PalChat
import PalDesign
import SwiftUI
import Testing

#if os(macOS)
import AppKit
#else
import UIKit
#endif

@testable import Pal

#if os(macOS)
private typealias NativeField = ComposerNSTextView
private typealias NativeView = NSView
#else
private typealias NativeField = ComposerUITextView
private typealias NativeView = UIView
#endif

@MainActor
@Observable
private final class FocusModel {
    var draft = ""
    var selection: TextSelection?
    var focused = false
    var requests = 0
    @ObservationIgnored var focusWritten: (Bool) -> Void = { _ in }
}

private struct FieldHost: View {
    let model: FocusModel
    let placeholder: String

    var body: some View {
        ComposerTextField(
            text: Binding(get: { model.draft }, set: { model.draft = $0 }),
            selection: Binding(get: { model.selection }, set: { model.selection = $0 }),
            isFocused: Binding(get: { model.focused }, set: {
                model.focused = $0
                model.focusWritten($0)
            }),
            bots: ComposerBots(), placeholder: placeholder, lineLimit: 1...5, onKey: { _ in false }, onSubmit: {}
        )
    }
}

private struct ComposerHost: View {
    let model: FocusModel
    let placeholder: String

    @State private var draft = ""
    @State private var dictation = DictationController()
    @State private var composerFocused = false

    var body: some View {
        ChatComposer(
            botName: "Atlas", accent: nil, answersQuestion: false, attachments: [], slashItems: nil, refreshSlashItems: {},
            fileRefResult: nil, loadFileRefs: { _ in }, replyTarget: nil, cancelReply: {}, canSend: true, dictation: dictation,
            draft: $draft, focused: $composerFocused, send: { _ in }, openVoiceMode: nil, removeAttachment: { _ in },
            attachPhotos: { _ in }, attachCapture: { _ in }, attach: { _ in }, prompt: placeholder
        )
        .onChange(of: model.requests) { composerFocused = true }
    }
}

@MainActor
private final class FocusStage {
    private static let flipLimit = 6
    private static let settleTurns = 20

    let field: NativeField
    private(set) var flips: [Bool] = []
    private(set) var focusLostFrom = ""
    private var redraws = 0
    private let content: (String) -> AnyView
    #if os(macOS)
    private let window: NSWindow
    private let host: NSHostingView<AnyView>
    #else
    private let window: UIWindow
    private let host: UIHostingController<AnyView>
    #endif

    enum StageError: Error { case noField, noScene }

    init(_ content: @escaping (String) -> AnyView) throws {
        self.content = content
        let size = CGSize(width: 390, height: 200)
        #if os(macOS)
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        host = NSHostingView(rootView: content("0"))
        host.frame = CGRect(origin: .zero, size: size)
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        let root: NativeView = host
        #else
        guard let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first else { throw StageError.noScene }
        window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        host = UIHostingController(rootView: content("0"))
        window.rootViewController = host
        window.makeKeyAndVisible()
        host.view.layoutIfNeeded()
        let root: NativeView = host.view
        #endif
        guard let found = Self.find(in: root) else { throw StageError.noField }
        field = found
        #if !os(macOS)
        found.inputView = UIView()
        #endif
        let report = found.focusChanged
        found.focusChanged = { [weak self] focused in
            guard let self, flips.count < Self.flipLimit else { return }
            flips.append(focused)
            if !focused { focusLostFrom = Thread.callStackSymbols.joined(separator: "\n") }
            report(focused)
        }
    }

    private static func find(in view: NativeView) -> NativeField? {
        if let field = view as? NativeField { return field }
        return view.subviews.lazy.compactMap { find(in: $0) }.first
    }

    var isFocused: Bool {
        #if os(macOS)
        window.firstResponder === field
        #else
        field.isFirstResponder
        #endif
    }

    private var shownPlaceholder: String? {
        #if os(macOS)
        field.placeholder.string
        #else
        field.placeholderLabel.attributedText?.string
        #endif
    }

    func click() {
        #if os(macOS)
        window.makeFirstResponder(field)
        #else
        _ = field.becomeFirstResponder()
        #endif
    }

    func leave() {
        #if os(macOS)
        window.makeFirstResponder(nil)
        #else
        _ = field.resignFirstResponder()
        #endif
    }

    func redraw() {
        redraws += 1
        host.rootView = content("\(redraws)")
        layout()
        #expect(shownPlaceholder == "\(redraws)", "the field was not updated")
    }

    private func layout() {
        #if os(macOS)
        host.needsLayout = true
        host.layoutSubtreeIfNeeded()
        #else
        host.view.setNeedsLayout()
        host.view.layoutIfNeeded()
        #endif
    }

    func settle() async throws {
        for _ in 0..<Self.settleTurns where flips.count < Self.flipLimit {
            try await Task.sleep(for: .milliseconds(10))
            layout()
        }
    }

    func close() {
        #if os(macOS)
        window.contentView = nil
        window.close()
        #else
        window.isHidden = true
        window.rootViewController = nil
        #endif
    }
}

@MainActor
@Suite("Composer focus", .serialized)
struct ComposerFocusTests {
    private func fieldStage(_ model: FocusModel) throws -> FocusStage {
        try FocusStage { AnyView(FieldHost(model: model, placeholder: $0)) }
    }

    private func composerStage(_ model: FocusModel) throws -> FocusStage {
        let appearance = AppearanceStore()
        #if os(macOS)
        let shell = MacShell(defaults: UserDefaults(suiteName: "composer-focus-\(UUID().uuidString)") ?? .standard)
        return try FocusStage { AnyView(ComposerHost(model: model, placeholder: $0).environment(shell).hermesTheme(mode: appearance.mode)) }
        #else
        return try FocusStage { AnyView(ComposerHost(model: model, placeholder: $0).hermesTheme(mode: appearance.mode)) }
        #endif
    }

    @Test("a redraw between the click and the focus report leaves the field focused")
    func redrawRightAfterAClick() async throws {
        let model = FocusModel()
        let stage = try fieldStage(model)
        defer { stage.close() }
        stage.click()
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true], "\(stage.focusLostFrom)")
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true], "\(stage.focusLostFrom)")
        #expect(stage.isFocused)
        #expect(model.focused)
    }

    @Test("a redraw between leaving the field and the focus report leaves it unfocused")
    func redrawRightAfterLeaving() async throws {
        let model = FocusModel()
        let stage = try fieldStage(model)
        defer { stage.close() }
        stage.click()
        try await stage.settle()
        stage.leave()
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true, false])
        #expect(!stage.isFocused)
        #expect(!model.focused)
    }

    @Test("leaving the field as its focus report lands does not pull focus back")
    func leavingAsTheReportLands() async throws {
        let model = FocusModel()
        let stage = try fieldStage(model)
        defer { stage.close() }
        model.focusWritten = { [weak model, weak stage] focused in
            guard focused else { return }
            model?.focusWritten = { _ in }
            stage?.leave()
            stage?.redraw()
        }
        stage.click()
        try await stage.settle()
        #expect(stage.flips == [true, false])
        #expect(!stage.isFocused)
        #expect(!model.focused)
    }

    @Test("a request from the app moves focus once in each direction")
    func appRequestsMoveFocusOnce() async throws {
        let model = FocusModel()
        let stage = try fieldStage(model)
        defer { stage.close() }
        model.focused = true
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true])
        #expect(stage.isFocused)
        model.focused = false
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true, false])
        #expect(!stage.isFocused)
    }

    @Test("a request the app withdraws before it runs does nothing")
    func withdrawnRequest() async throws {
        let model = FocusModel()
        let stage = try fieldStage(model)
        defer { stage.close() }
        model.focused = true
        stage.redraw()
        model.focused = false
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips.isEmpty)
        #expect(!stage.isFocused)
        #expect(!model.focused)
    }

    @Test("a field that opens with focus requested takes it once")
    func opensFocused() async throws {
        let model = FocusModel()
        model.focused = true
        let stage = try fieldStage(model)
        defer { stage.close() }
        try await stage.settle()
        #expect(stage.flips == [true])
        #expect(stage.isFocused)
    }

    @Test("the chat composer keeps focus when it redraws right after a click")
    func composerRedrawRightAfterAClick() async throws {
        let stage = try composerStage(FocusModel())
        defer { stage.close() }
        stage.click()
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true])
        #expect(stage.isFocused)
    }

    @Test("the chat composer takes focus each time the app asks for it")
    func composerRequests() async throws {
        let model = FocusModel()
        let stage = try composerStage(model)
        defer { stage.close() }
        model.requests += 1
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true])
        stage.leave()
        try await stage.settle()
        #expect(stage.flips == [true, false])
        model.requests += 1
        stage.redraw()
        try await stage.settle()
        #expect(stage.flips == [true, false, true])
        #expect(stage.isFocused)
    }
}
