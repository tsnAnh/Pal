import Foundation
import PalClient
import PalConnect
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
        for state in ["active", "main", "inactive"] {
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
private func shot(_ name: String, width: CGFloat, height: CGFloat, @ViewBuilder _ content: () -> some View) async throws {}
#endif

private final class GrantsRPC: ConnectRPC {
    let reply: JSONValue
    init(_ reply: JSONValue) { self.reply = reply }
    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue { reply }
}

@MainActor
@Suite("Permission screens render", .serialized)
struct PermissionScreensRender {
    private let morning: Double = 1_800_000_000

    private var cardWidth: CGFloat {
        #if os(macOS)
        560
        #else
        UIScreen.main.bounds.width
        #endif
    }

    private func transcript(connected: Bool, waiting: [JSONValue]? = nil, settled: String? = nil) throws -> SecureFormCard {
        let request: JSONValue = [
            "kind": "form", "prompt_id": "cr-0123456789abcdef", "execution_generation": 0, "form_kind": "permission",
            "title": "Juno", "purpose": "Đọc ghi chú phát hành để soạn bản tin tuần cho nhóm.", "service": "notion",
            "service_name": "Notion", "fields": [], "connected": .bool(connected),
            "capabilities": ["Đọc trang và cơ sở dữ liệu", "Tạo và sửa trang", "Tìm trong không gian làm việc"],
            "created_at": .double(morning),
            "waiting": .array(waiting ?? [["origin": "chat", "name": .null, "since": .double(morning)]]),
        ]
        var transcript = Transcript()
        let snapshot: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0]
        _ = transcript.reconcile(with: try snapshot.decoded(as: SessionSnapshot.self))
        _ = transcript.apply(SessionEventFrame(event: SessionEvent(type: "form.request", payload: request), sessionID: "s1", seq: 1, replayEpoch: "e1"))
        if let settled {
            let event: JSONValue = ["prompt_id": "cr-0123456789abcdef", "execution_generation": 0, "status": .string(settled)]
            _ = transcript.apply(SessionEventFrame(event: SessionEvent(type: "form.settled", payload: event), sessionID: "s1", seq: 2, replayEpoch: "e1"))
        }
        return try #require(transcript.items.compactMap(\.secureFormCard).first)
    }

    @Test func cards() async throws {
        let asked = try transcript(connected: true)
        let offline = try transcript(connected: false)
        let waiting = try transcript(connected: true, waiting: [["origin": "cron", "name": "Bản tin sáng", "since": .double(morning)]])
        for (name, card) in [("card-ask", asked), ("card-not-connected", offline), ("card-waiting", waiting)] {
            try await shot(name, width: cardWidth, height: 420) {
                SecureFormPermissionView(
                    form: SecureFormModel(request: card.request), botName: "Juno", botProfile: nil, answer: { _ in .denied }
                )
                .padding(16)
            }
        }
        for outcome in ["allowed", "denied"] {
            let record = try #require(try transcript(connected: true, settled: outcome).record)
            try await shot("card-\(outcome)", width: cardWidth, height: 220) {
                SecureFormRecordCard(record: record, botName: "Juno").padding(16)
            }
        }
    }

    @Test func appPermissionsPage() async throws {
        let roster = try rebuildRoster()
        let hub = SettingsHub(connection: roster.connection, roster: roster)
        let rows: JSONValue = [
            "readable": true,
            "bots": [
                ["bot": "juno", "name": "Juno", "all_apps": false, "allowed_count": 3, "connected_count": 9],
                ["bot": "mai", "name": "Mai", "all_apps": true, "allowed_count": 9, "connected_count": 9],
                ["bot": "tam", "name": "Trợ lý nghiên cứu thị trường", "all_apps": false, "allowed_count": 0, "connected_count": 9],
            ],
        ]
        roster.connection.surfaces.remember(try rows.decoded(as: ConnectorAccessBots.self), SurfaceKey.screen("connector-access"))
        #if os(macOS)
        let size = CGSize(width: 720, height: 560)
        #else
        let size = UIScreen.main.bounds.size
        #endif
        try await shot("settings-app-permissions", width: size.width, height: size.height) {
            AppAccessScreen(hub: hub, openApps: { _ in }, back: {})
        }
    }

    @Test func botsThatCanUseIt() async throws {
        let roster = try rebuildRoster()
        let parent = try setupRouteModel([setupRouteApp("notion", .mcpOAuth, status: .connected)])
        let pool = DeviceHostPool(connection: roster.connection, consent: DevicePermissionPresenter(botName: { $0 }))
        let dependencies = AppsDependencies(connection: roster.connection, hostPool: pool, roster: roster)
        let names = ["Juno", "Mai", "Trợ lý nghiên cứu thị trường", "Bình", "Lan"]
        let grants: [JSONValue] = names.enumerated().map { index, name in
            ["bot": .string("b\(index)"), "name": .string(name), "allowed": .bool(index < 2), "all_apps": false]
        }
        let service = ConnectorAccessService(rpc: GrantsRPC([
            "readable": true, "connector": "notion", "name": "Notion", "connected": true, "bots": .array(grants),
        ]))
        try await shot("connector-bots", width: cardWidth, height: 420) {
            ConnectorAccessCard(parent: parent, connector: "notion", service: service)
                .padding(16)
                .environment(dependencies)
        }
    }
}
