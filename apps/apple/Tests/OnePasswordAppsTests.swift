import Foundation
import PalConnect
import PalProtocol
import Synchronization
import Testing

@testable import Pal

private final class OnePasswordGateway: ConnectRPC {
    private let methods = Mutex<[String]>([])

    var called: [String] { methods.withLock { $0 } }

    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue {
        methods.withLock { $0.append(method) }
        switch method {
        case "connectors.catalog":
            return ["connectors": [
                ["slug": "notion", "name": "Notion", "method": "mcp_oauth", "status": "connected", "allowed": false],
                ["slug": "onepassword", "name": "1Password", "method": "service_account", "status": "not_connected"],
            ]]
        case "mcp.catalog", "mcp.servers.list":
            return ["servers": []]
        default:
            throw ConnectAppsError.unavailable
        }
    }
}

@Suite("Apps page 1Password", .serialized)
@MainActor
struct OnePasswordAppsTests {
    @Test func itLeadsAddAppsAndConnectOpensItsOwnScreen() async throws {
        let gateway = OnePasswordGateway()
        let model = try setupRouteModel([], rpc: gateway)
        await model.reload()
        #expect(model.workbench.addable.map(\.app.id) == ["connector:onepassword", "connector:notion"])
        let entry = try #require(model.workbench.addable.first)
        #expect(entry.app.capsuleTitle == "Connect")
        model.performRowAction(entry.app, state: entry.row.state)
        #expect(model.openDetailsRoute == ConnectorDetailsRoute(appID: "connector:onepassword"))
        #expect(model.ownerSetup == nil && model.credentialPrompt == nil && model.notice == nil)
        for _ in 0..<50 { await Task.yield() }
        #expect(!gateway.called.contains { $0.hasPrefix("connectors.onepassword") || $0 == "mcp.servers.add" })
    }

    private func vietnameseBundle() throws -> Bundle {
        try #require(Bundle.main.url(forResource: "vi", withExtension: "lproj").flatMap { Bundle(url: $0) })
    }

    @Test(arguments: [
        ("Connect", "Nối"), ("Connect 1Password", "Nối 1Password"), ("Web sign-in and API keys", "Đăng nhập web và dùng API key"),
        ("Check and connect", "Kiểm và nối"), ("What it can do", "Được làm gì"), ("Disconnect", "Ngắt kết nối"),
        ("API keys in commands", "API key trong lệnh"),
        (
            "Pal hides the key in the command’s results. The command holds the real key and could send it out.",
            "Pal che key trong kết quả lệnh. Lệnh vẫn giữ key thật và có thể gửi key ra ngoài."
        ),
    ])
    func theScreensHaveTheirVietnamese(key: String, value: String) throws {
        #expect(try vietnameseBundle().localizedString(forKey: key, value: nil, table: "OnePassword") == value)
    }

    @Test func theConnectedLineNamesVaultsAndItems() throws {
        let row: JSONValue = [
            "connected": true, "cli_installed": true, "needs_reconnect": false, "read_only": false,
            "vaults": [["name": "Pal", "items": 12]], "items": 12,
        ]
        let status = try row.decoded(as: OnePasswordStatus.self)
        #expect(status.connectedLine(bundle: try vietnameseBundle()) == "Đã nối · kho Pal, 12 mục")
    }
}
