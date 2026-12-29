import Foundation
import PalClient
import PalConnect
import Synchronization
import PalDesign
import PalProtocol
import PalRoster
import SwiftUI
import Testing

@testable import Pal
@testable import PalChat

private let outputRoot = URL(fileURLWithPath: "/tmp/pal-shots")
    .appending(path: ProcessInfo.processInfo.environment["PAL_SHOTS_LABEL"] ?? "with-vi")

private var platformName: String {
    #if os(macOS)
    "mac"
    #else
    "iphone"
    #endif
}

#if os(macOS)
@MainActor
private func shot(_ name: String, width: CGFloat, height: CGFloat, @ViewBuilder _ content: () -> some View) async throws {
    let directory = outputRoot.appending(path: platformName)
    let requests = URL(fileURLWithPath: "/tmp/pal-shots/requests")
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    try FileManager.default.createDirectory(at: requests, withIntermediateDirectories: true)
    let body = content()
    let size = CGSize(width: width, height: height)
    NSApp.setActivationPolicy(.regular)
    for dark in [false, true] {
        for state in ["active"] {
            let root = body.frame(width: size.width, height: size.height).background(PalTokens.content)
                .hermesTheme(mode: dark ? .dark : .light).environment(\.colorScheme, dark ? .dark : .light)
            let window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled, .closable], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            window.contentViewController = NSHostingController(rootView: root)
            window.setContentSize(size)
            window.setFrameOrigin(CGPoint(x: 80, y: 80))
            NSApp.activate(ignoringOtherApps: true)
            window.makeKeyAndOrderFront(nil)
            let panel = NSPanel(contentRect: CGRect(x: 900, y: 80, width: 200, height: 80), styleMask: [.titled], backing: .buffered, defer: false)
            panel.isReleasedWhenClosed = false
            if state == "main" {
                window.makeMain()
                panel.makeKeyAndOrderFront(nil)
            }
            defer { panel.close() }
            try await Task.sleep(for: .seconds(1.5))
            let stem = "\(name)-\(dark ? "dark" : "light")-\(state)"
            let file = directory.appending(path: "\(stem).png")
            let request = requests.appending(path: "\(stem).req")
            try "\(state) \(window.windowNumber) \(file.path)\n".write(to: request, atomically: true, encoding: .utf8)
            let done = request.appendingPathExtension("done")
            for _ in 0 ..< 300 where !FileManager.default.fileExists(atPath: done.path) {
                try await Task.sleep(for: .milliseconds(100))
            }
            let report = "\(stem): appActive=\(NSApp.isActive) keyWindow=\(window.isKeyWindow) mainWindow=\(window.isMainWindow) captured=\(FileManager.default.fileExists(atPath: file.path))\n"
            let log = directory.appending(path: "states.txt")
            let previous = (try? String(contentsOf: log, encoding: .utf8)) ?? ""
            try (previous + report).write(to: log, atomically: true, encoding: .utf8)
            window.close()
        }
    }
}
#else
@MainActor
private func shot(_ name: String, width: CGFloat, height: CGFloat, @ViewBuilder _ content: () -> some View) async throws {
    let directory = outputRoot.appending(path: platformName)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    let body = content()
    for dark in [false, true] {
        let size = UIScreen.main.bounds.size
        let root = ZStack {
            PalTokens.content.ignoresSafeArea()
            body
        }
        .hermesTheme(mode: dark ? .dark : .light)
        let host = UIHostingController(rootView: root)
        host.overrideUserInterfaceStyle = dark ? .dark : .light
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
        let window = scene.map { UIWindow(windowScene: $0) } ?? UIWindow(frame: CGRect(origin: .zero, size: size))
        window.frame = CGRect(origin: .zero, size: size)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = dark ? .dark : .light
        window.rootViewController = host
        window.isHidden = false
        try await Task.sleep(for: .seconds(2))
        let image = UIGraphicsImageRenderer(size: size).image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
        try #require(image.pngData()).write(to: directory.appending(path: "\(name)-\(dark ? "dark" : "light").png"))
        window.isHidden = true
    }
}
#endif

private final class CaptureGateway: ConnectRPC {
    private let allowed = Mutex(false)
    private let refuses: Bool
    private let signIn: String

    init(refuses: Bool, signIn: String) {
        self.refuses = refuses
        self.signIn = signIn
    }

    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue {
        let now = allowed.withLock { $0 }
        func row(_ slug: String, _ name: String, _ status: String, _ isAllowed: Bool) -> JSONValue {
            [
                "slug": .string(slug), "name": .string(name), "category": "Docs and files", "method": "mcp_oauth", "status": .string(status),
                "sign_in": .string(signIn), "allowed": .bool(isAllowed),
            ]
        }
        switch method {
        case "connectors.catalog":
            return ["connectors": [
                row("notion", "Notion", "connected", now), row("linear", "Linear", "connected", true),
                row("canva", "Canva", "not_connected", false),
            ]]
        case "mcp.catalog", "mcp.servers.list":
            return ["servers": []]
        case "connectors.access.set":
            if refuses { throw ConnectAppsError.failed }
            allowed.withLock { $0 = true }
            return ["readable": true, "connector": "notion", "name": "Notion", "connected": true, "bots": []]
        default:
            throw ConnectAppsError.unavailable
        }
    }
}

@MainActor
@Suite("Permission screens render", .serialized)
struct PermissionScreensRender {
    private func capture(_ name: String, refuses: Bool = false, signIn: String = "gateway", allow: Bool) async throws {
        let model = try setupRouteModel([], rpc: CaptureGateway(refuses: refuses, signIn: signIn))
        await model.reload()
        if allow {
            await model.allow(try #require(model.catalog.apps.first { $0.id == "connector:notion" }))
            model.notice = nil
        }
        let roster = try rebuildRoster()
        let dependencies = AppsDependencies(
            connection: roster.connection,
            hostPool: DeviceHostPool(connection: roster.connection, consent: DevicePermissionPresenter(botName: { $0 })), roster: roster
        )
        #if os(macOS)
        try await shot(name, width: 760, height: 900) {
            AppsMacRoot(model: model, reservesCloseButton: false, header: { _ in EmptyView() }).environment(dependencies)
        }
        #else
        try await shot(name, width: UIScreen.main.bounds.width, height: UIScreen.main.bounds.height) {
            NavigationStack {
                AppsPhoneRoot(model: model, close: nil, header: { _ in EmptyView() })
            }
            .environment(dependencies)
        }
        #endif
    }

    @Test func appsPage() async throws {
        try await capture("apps-not-allowed", allow: false)
        try await capture("apps-allowed", allow: true)
        try await capture("apps-refused", refuses: true, signIn: "device", allow: true)
    }
}
