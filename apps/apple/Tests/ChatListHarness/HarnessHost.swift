import Foundation
import PalChat
import PalClient
import PalConnect
import PalDesign
import PalTransport
import SwiftUI

#if os(macOS)
import AppKit
#else
import UIKit
#endif

@testable import Pal

struct HarnessIdleConnector: ChatConnector {
    func connect() async throws -> GatewayConnection {
        try await Task.sleep(for: .seconds(86_400))
        throw CancellationError()
    }
}

@MainActor
struct HarnessEnvironment {
    let hub: SettingsHub
    let autoApprove: ActionAutoApprove
    let appearance: AppearanceStore
    let router: AppRouter
    let teach: TeachModel
    let model: ChatModel
    #if os(macOS)
    let shell: MacShell
    let shortcuts: ShortcutStore
    #endif

    init(model: ChatModel) {
        let roster = model.roster
        let connection = roster.connection
        hub = SettingsHub(connection: connection, roster: roster)
        autoApprove = ActionAutoApprove { method, params in try await connection.rpc(method, params) }
        appearance = AppearanceStore()
        router = AppRouter(capabilities: [.botProfile, .connectApps, .kanban])
        teach = BotsKit(connection: connection).teach(for: model.bot.name, displayName: model.bot.displayName)
        self.model = model
        #if os(macOS)
        let defaults = UserDefaults(suiteName: "chat-list-harness-\(UUID().uuidString)") ?? .standard
        shell = MacShell(defaults: defaults)
        shortcuts = ShortcutStore(defaults: defaults)
        #endif
    }

    func root() -> AnyView {
        let chat = ChatView(model: model, teach: teach, router: router)
        #if os(macOS)
        let content = AnyView(chat.environment(shell).environment(shortcuts))
        #else
        let content = AnyView(NavigationStack { chat })
        #endif
        return AnyView(
            content
                .environment(hub)
                .environment(autoApprove)
                .environment(appearance)
                .hermesTheme(mode: appearance.mode)
                .macModalEnvironment()
        )
    }
}

@MainActor
final class HarnessHost {
    static let framePeriod: TimeInterval = 1.0 / 120.0

    #if os(macOS)
    let inner: MacChatBenchHost
    var root: NSView { inner.view }
    #else
    let window: UIWindow
    let controller: UIHostingController<AnyView>
    let width: CGFloat
    var root: UIView { controller.view }
    #endif

    var usesAccessibility = false

    static var platform: String {
        #if os(macOS)
        "mac"
        #else
        "ios"
        #endif
    }

    static var defaultSize: CGSize {
        #if os(macOS)
        MacChatBench.pane
        #else
        CGSize(width: 393, height: 852)
        #endif
    }

    #if os(macOS)
    init(root: AnyView, size: CGSize) async throws {
        inner = MacChatBenchHost(root: root, size: size)
    }
    #else
    init(root: AnyView, size: CGSize) async throws {
        var scene: UIWindowScene?
        for _ in 0..<200 {
            scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
            if scene != nil { break }
            try await Task.sleep(for: .milliseconds(25))
        }
        guard let scene else { throw HarnessError.noWindowScene }
        HarnessAccessibilityEnabler.enable()
        controller = UIHostingController(rootView: root)
        window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.rootViewController = controller
        window.windowLevel = UIWindow.Level.alert + 1
        window.isHidden = false
        width = size.width
    }
    #endif

    func setAccessibility(_ enabled: Bool) {
        usesAccessibility = enabled
        #if os(macOS)
        NSApplication.shared.accessibilitySetValue(enabled as NSNumber, forAttribute: NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface"))
        #endif
    }

    func close() {
        if usesAccessibility { setAccessibility(false) }
        #if os(macOS)
        inner.close()
        #else
        window.isHidden = true
        window.rootViewController = nil
        #endif
    }

    func setHeight(_ height: Double) {
        #if os(macOS)
        let frame = inner.window.frame
        var next = frame
        next.size.height = height
        next.origin.y = frame.maxY - height
        inner.window.setFrame(next, display: true)
        #else
        window.frame = CGRect(x: 0, y: 0, width: width, height: height)
        #endif
    }

    func beginUserScroll() {
        #if os(macOS)
        inner.liveScroll(NSScrollView.willStartLiveScrollNotification)
        #else
        if let scrollView = transcriptScrollView { scrollView.delegate?.scrollViewWillBeginDragging?(scrollView) }
        #endif
    }

    func endUserScroll() {
        #if os(macOS)
        inner.liveScroll(NSScrollView.didEndLiveScrollNotification)
        #else
        if let scrollView = transcriptScrollView { scrollView.delegate?.scrollViewDidEndDragging?(scrollView, willDecelerate: false) }
        #endif
    }

    func scrollTowardOlder(by points: Double) {
        #if os(macOS)
        inner.scroll(by: points)
        #else
        guard let scrollView = transcriptScrollView else { return }
        let oldest = -scrollView.adjustedContentInset.top
        let newest = scrollView.contentSize.height + scrollView.adjustedContentInset.bottom - scrollView.bounds.height
        let next = min(max(oldest, scrollView.contentOffset.y - points), newest)
        scrollView.setContentOffset(CGPoint(x: scrollView.contentOffset.x, y: next), animated: false)
        #endif
    }

    func activate(identifier: String) -> Bool {
        guard let node = accessibilityNodes().first(where: { $0.identifier == identifier })?.node else { return false }
        #if os(macOS)
        let press = Selector(("accessibilityPerformPress"))
        guard node.responds(to: press) else { return false }
        _ = node.perform(press)
        return true
        #else
        return node.accessibilityActivate()
        #endif
    }

    func debugShot(_ name: String) {
        #if os(iOS)
        guard let directory = ProcessInfo.processInfo.environment["HARNESS_OUT"] else { return }
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
        let image = renderer.image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
        try? image.pngData()?.write(to: URL(filePath: directory).appending(path: "\(name).png"))
        #endif
    }

    func debugDump() {
        var lines: [String] = []
        var seen = Set<ObjectIdentifier>()
        func visit(_ node: NSObject, depth: Int) {
            guard depth < 12, seen.insert(ObjectIdentifier(node)).inserted else { return }
            let label = node.responds(to: Selector(("accessibilityLabel"))) ? (node.value(forKey: "accessibilityLabel") as? String ?? "") : ""
            lines.append(String(repeating: " ", count: depth) + "\(type(of: node)) label=\(label.prefix(30))")
            for child in accessibilityChildren(of: node) { visit(child, depth: depth + 1) }
        }
        visit(root, depth: 0)
        print("HARNESS_DEBUG nodes=\(seen.count)")
        for line in lines.prefix(150) { print("HARNESS_DEBUG \(line)") }
        for entry in accessibilityNodes() { print("HARNESS_DEBUG node \(entry.label?.prefix(12) ?? "") id=\(entry.identifier ?? "") \(entry.span)") }
    }

    func hasAccessibilityElement(identifier: String) -> Bool {
        accessibilityNodes().contains { $0.identifier == identifier }
    }

    struct AccessibilityNode {
        let node: NSObject
        let label: String?
        let identifier: String?
        let span: HarnessSpan
    }

    func sample() -> HarnessSample {
        var sample = HarnessSample()
        sample.top = 0
        sample.bottom = Double(root.bounds.height)
        collectViews(into: &sample)
        if usesAccessibility || Self.platform == "ios" {
            for entry in accessibilityNodes() {
                guard let label = entry.label, let tag = HarnessTag.parse(label), sample.rows[tag] == nil else { continue }
                sample.rows[tag] = entry.span
            }
        }
        return sample
    }
}

#if os(iOS)
enum HarnessAccessibilityEnabler {
    nonisolated(unsafe) private static var enabled = false

    static func enable() {
        guard !enabled else { return }
        enabled = true
        guard let handle = dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW) else { return }
        for symbol in ["_AXSSetAutomationEnabled", "_AXSApplicationAccessibilitySetEnabled"] {
            guard let address = dlsym(handle, symbol) else { continue }
            typealias Setter = @convention(c) (Bool) -> Void
            unsafeBitCast(address, to: Setter.self)(true)
        }
    }
}
#endif

enum HarnessError: Error {
    case noWindowScene
}
