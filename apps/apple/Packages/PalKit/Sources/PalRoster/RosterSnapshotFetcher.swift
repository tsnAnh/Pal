import Foundation
import PalProtocol
import PalTransport

public typealias GatewayCall = @Sendable (_ method: String, _ params: JSONValue?) async throws -> JSONValue

public enum RosterSnapshotFetcher {
    public static func fetch(call: @escaping GatewayCall, now: Date = Date()) async throws -> RosterSnapshot {
        let result = try await call("profiles.list", ["include_sessions": true])
        let rows = result["profiles"]?.arrayValue ?? []
        let live = try await liveStates(for: rows, call: call)
        try Task.checkCancellation()
        return RosterSnapshot(
            profiles: rows, live: live, receivedAt: now, capabilities: RosterCapabilities(listResult: result)
        )
    }

    public static func fetch(on connection: GatewayConnection, now: Date = Date()) async throws -> RosterSnapshot {
        try await fetch(call: { method, params in try await connection.call(method, params: params) }, now: now)
    }

    private static func liveStates(for rows: [JSONValue], call: @escaping GatewayCall) async throws -> [String: BotLiveState] {
        try await withThrowingTaskGroup(of: (String, BotLiveState).self) { group in
            for row in rows {
                guard let name = row["name"]?.stringValue else { continue }
                let worker = row["worker_session"]?["last_active"]?.timeIntervalValue
                group.addTask {
                    let sessions = try await activeSessions(of: name, call: call)
                    return (name, BotLiveState(sessions: sessions, workerLastActive: worker))
                }
            }
            var states: [String: BotLiveState] = [:]
            for try await (name, state) in group { states[name] = state }
            return states
        }
    }

    private static func activeSessions(of profile: String, call: GatewayCall) async throws -> [LiveSessionStatus] {
        let result: JSONValue
        do {
            result = try await call("session.active_list", ["profile": .string(profile)])
        } catch let error as GatewayTransportError {
            if case .closed = error { throw error }
            return []
        } catch is CancellationError {
            throw CancellationError()
        } catch {
            return []
        }
        guard let rows = result["sessions"]?.arrayValue else { return [] }
        return rows.map { row in
            row["status"]?.stringValue.flatMap(LiveSessionStatus.init(rawValue:)) ?? .unknown
        }
    }
}

extension RosterSnapshot {
    public func activity(of profile: String, link: GatewayLink = .connected) -> BotActivity? {
        guard profiles.contains(where: { $0["name"]?.stringValue == profile }) else { return nil }
        return BotActivity.derive(link: link, live: live[profile], hasLocalPrompt: false, now: receivedAt)
    }
}

extension JSONValue {
    fileprivate var timeIntervalValue: TimeInterval? {
        switch self {
        case .int(let value): TimeInterval(value)
        case .double(let value): value
        default: nil
        }
    }
}
