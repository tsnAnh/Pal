import Foundation
import PalProtocol
import PalSettings
import PalTransport
import Synchronization
import Testing

private final class Gateway: Sendable {
    private let state: Mutex<(replies: [String: [JSONValue]], calls: [(String, JSONValue?)])>

    init(_ replies: [String: [JSONValue]]) { state = Mutex((replies, [])) }

    var calls: [(String, JSONValue?)] { state.withLock { $0.calls } }

    var api: SettingsAPI {
        SettingsAPI(profile: "default") { [self] method, params in
            try state.withLock { state in
                state.calls.append((method, params))
                guard var left = state.replies[method], let next = left.first else {
                    throw GatewayTransportError.rpc(RPCError(code: 5410, message: "failed"))
                }
                if left.count > 1 { left.removeFirst(); state.replies[method] = left }
                return next
            }
        }
    }
}

private func usage(
    level: String = "normal", mode: String = "protect", measured: Bool = true, cleaning: Bool = false, cleanedAt: Double? = nil,
    used: Int = 30, budget: Int = 0
) -> JSONValue {
    let bot: JSONValue = .object([
        "profile": "scout", "bytes": .int(30), "limit_bytes": .int(50), "over_limit": .bool(false), "measured": .bool(true), "types": .array([]),
    ])
    return .object([
        "level": .string(level), "mode": .string(mode), "free_bytes": .int(100), "total_bytes": .int(200), "used_bytes": .int(used),
        "budget_bytes": .int(budget), "measured": .bool(measured), "cleaning": .bool(cleaning), "last_clean_bytes": .int(7),
        "last_clean_at": cleanedAt.map { .double($0) } ?? .null, "bots": .array([bot]), "shared": .array([]), "other_apps": .array([]),
    ])
}

private let preview: JSONValue = .object(["bytes": .int(7), "items": .array([.object(["title": "Browser cache", "bytes": .int(7)])])])

@MainActor
private func model() -> StorageModel { StorageModel(pause: { await Task.yield() }) }

@MainActor
@Suite("Storage model")
struct StorageModelTests {
    @Test func theFirstMeasurementIsAwaitedBeforeThePreview() async {
        let gateway = Gateway(["storage.usage": [usage(measured: false), usage(measured: false), usage()], "storage.clean.preview": [preview]])
        let model = model()
        await model.load(api: gateway.api)
        #expect(model.usage?.measured == true)
        #expect(model.preview?.bytes == 7)
        #expect(gateway.calls.map(\.0) == ["storage.usage", "storage.usage", "storage.usage", "storage.clean.preview"])
    }

    @Test func aCleanUpEndsOnlyWhenTheGatewayRecordsIt() async {
        let gateway = Gateway([
            "storage.usage": [usage(cleanedAt: 1), usage(cleanedAt: 1), usage(cleaning: true, cleanedAt: 1), usage(cleanedAt: 1), usage(cleanedAt: 2)],
            "storage.clean.preview": [preview], "storage.clean": [.object(["started": .bool(true)])],
        ])
        let model = model()
        await model.load(api: gateway.api)
        await model.clean(api: gateway.api)
        #expect(model.freedBytes == 7)
        #expect(!model.isCleaning && !model.cleanFailed)
        #expect(model.usage?.lastCleanAt == 2)
    }

    @Test func aCleanUpThatNeverReportsBackFailsInsteadOfSpinning() async {
        let gateway = Gateway(["storage.usage": [usage()], "storage.clean.preview": [preview], "storage.clean": [.object(["started": .bool(true)])]])
        let model = model()
        await model.load(api: gateway.api)
        await model.clean(api: gateway.api)
        #expect(model.cleanFailed && !model.isCleaning && model.freedBytes == nil)
    }

    @Test func aRefusedSettingKeepsTheOldValue() async {
        let gateway = Gateway(["storage.usage": [usage()], "storage.clean.preview": [preview]])
        let model = model()
        await model.load(api: gateway.api)
        await model.setLimit(bot: "scout", gigabytes: 20, api: gateway.api)
        #expect(model.saveFailure == .limit && !model.isSaving)
        #expect(model.usage?.bots.first?.limitBytes == 50)
        #expect(gateway.calls.last?.1 == .object(["bot": "scout", "limit_gb": .int(20)]))
    }

    @Test(arguments: [
        ("normal", "protect", 0, StorageOverview.Level.plenty), ("high", "protect", 0, .low), ("critical", "enforce", 0, .full),
        ("critical", "report", 0, .low), ("normal", "protect", 20, .overBudget), ("normal", "off", 20, .plenty),
    ])
    func theScreenSaysWorkIsPausedOnlyWhenItIs(level: String, mode: String, budget: Int, expected: StorageOverview.Level) throws {
        let data = try JSONEncoder().encode(usage(level: level, mode: mode, budget: budget))
        let decoded = try SettingsWire.decoder.decode(SettingsWire.StorageUsage.self, from: data)
        #expect(StorageOverview(decoded).level == expected)
        #expect(StorageOverview(decoded).other == 70)
    }
}
