import CryptoKit
import Foundation
import PalBlackBox
import PalDiagnostics
import PalReport

struct ReportEnvironment {
    var account: @MainActor () -> String?
    var isLive: @MainActor () -> Bool
    var call: ReportOutbox.Call
    var capture: @MainActor () -> ReportScreenCapture?
    var chatScope: @MainActor () -> String?
    var snapshot: @Sendable () -> BlackBoxSnapshot
    var savedSnapshot: @Sendable () async -> BlackBoxSnapshot?
    var device: @MainActor () -> String
    var appVersion: String
    var runningBuild: @MainActor () -> String
    var directory: URL
    var defaults: UserDefaults
    var now: @Sendable () -> Date
    var pause: @Sendable (Duration) async throws -> Void
    var bannerLifetime: Duration
    var refreshInterval: Duration
    var retryInterval: Duration
}

extension ReportEnvironment {
    static let bannerLifetime = Duration.seconds(10)
    static let refreshInterval = Duration.seconds(60)
    static let retryInterval = Duration.seconds(15)
    static let callTimeout = Duration.seconds(20)

    @MainActor
    static func live(connection: ConnectionModel, router: AppRouter) -> ReportEnvironment {
        let info = Bundle.main.infoDictionary
        let store = BlackBoxStore(fileURL: BlackBoxStore.cachesURL(), diagnostics: .osLog())
        return ReportEnvironment(
            account: { connection.phase == .signedOut || connection.userName.isEmpty ? nil : connection.accountKey },
            isLive: { connection.isConnected },
            call: { method, params in try await connection.rpc(method, params, timeout: callTimeout, recordingFaults: false) },
            capture: { ReportWindowCapture.take(onChatRoute: router.path.last?.drawsChatText == true) },
            chatScope: { router.path.last?.chatScope },
            snapshot: { BlackBox.shared.snapshot() },
            savedSnapshot: { await store.load() },
            device: { "\(DeviceInfo.hardwareIdentifier), \(DeviceInfo.osDescription)" },
            appVersion: info?["CFBundleShortVersionString"] as? String ?? "",
            runningBuild: { info?["CFBundleVersion"] as? String ?? "" },
            directory: URL.applicationSupportDirectory.appending(path: "Pal/Reports", directoryHint: .isDirectory),
            defaults: .standard,
            now: { Date() },
            pause: { try await Task.sleep(for: $0) },
            bannerLifetime: bannerLifetime,
            refreshInterval: refreshInterval,
            retryInterval: retryInterval
        )
    }
}

enum ReportAccountHash {
    static func of(_ accountKey: String) -> String {
        SHA256.hash(data: Data("pal.report.account|\(accountKey)".utf8)).map { String(format: "%02x", $0) }.joined()
    }
}

extension AppRoute {
    var chatScope: String? {
        switch self {
        case .chat(let botName): botName
        case .room(let roomID): "room:\(roomID)"
        default: nil
        }
    }

    var drawsChatText: Bool {
        switch self {
        case .chat, .room, .botThread: true
        default: false
        }
    }
}
