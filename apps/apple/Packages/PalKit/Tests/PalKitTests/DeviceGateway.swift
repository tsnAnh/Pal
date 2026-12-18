import PalProtocol
import Synchronization

final class DeviceGateway: Sendable {
    private let calls = Mutex<[(method: String, params: JSONValue?)]>([])
    private let states: Mutex<[String: String]>
    private let refusedProfiles = Mutex<Set<String>>([])

    init(states: [String: String]) {
        self.states = Mutex(states)
    }

    func refuse(_ profile: String, _ refused: Bool) {
        refusedProfiles.withLock { if refused { $0.insert(profile) } else { $0.remove(profile) } }
    }

    func handle(_ method: String, _ params: JSONValue?, _ connection: Int) -> FakeGateway.Reply {
        calls.withLock { $0.append((method, params)) }
        switch method {
        case "client.hello":
            if let profile = params?["profile"]?.stringValue, refusedProfiles.withLock({ $0.contains(profile) }) {
                return .failure(RPCError(code: 4001, message: "profile_mismatch", data: ["reason": "profile_mismatch"]))
            }
            return .result(["recorded": true, "same_host": false])
        case "device_connectors.list":
            return .result(statuses())
        case "device_connectors.set":
            if let id = params?["id"]?.stringValue, let state = params?["state"]?.stringValue { states.withLock { $0[id] = state } }
            return .result(statuses())
        case "device.tool.respond":
            return .result(["recorded": true])
        case "gateway.ping":
            return .result(["ok": true])
        default:
            return .failure(RPCError(code: -32601, message: "unknown_method", data: ["reason": "unknown_method"]))
        }
    }

    private func statuses() -> JSONValue {
        let rows: [JSONValue] = DeviceConnectorID.allCases.map { id in
            [
                "id": .string(id.rawValue), "title": .string(id.rawValue.capitalized), "subtitle": "",
                "state": .string(states.withLock { $0[id.rawValue] } ?? "off"), "os_permission": "granted",
            ]
        }
        return ["device_id": "device-1234", "connectors": .array(rows)]
    }

    func responses() -> [JSONValue] {
        calls.withLock { $0.filter { $0.method == "device.tool.respond" }.compactMap(\.params) }
    }

    func enrollments() -> [String] {
        calls.withLock { $0.filter { $0.method == "client.hello" }.compactMap { $0.params?["profile"]?.stringValue } }
    }

    func connectorCalls(_ method: String) -> [JSONValue?] {
        calls.withLock { $0.filter { $0.method == method }.map(\.params) }
    }
}
