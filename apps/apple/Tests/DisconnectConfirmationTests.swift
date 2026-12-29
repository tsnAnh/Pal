#if os(iOS)
import Foundation
import PalConnect
import PalDevice
import PalProtocol
import PalRoster
import SwiftUI
import Testing

@testable import Pal

private final class ConnectedAppGateway: ConnectRPC {
    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue {
        switch method {
        case "connectors.catalog":
            return ["connectors": [["slug": "notion", "name": "Notion", "method": "mcp_oauth", "status": "connected", "allowed": true]]]
        case "mcp.catalog", "mcp.servers.list":
            return ["servers": []]
        default:
            throw ConnectAppsError.unavailable
        }
    }
}

enum AppsRoute: CaseIterable, Sendable {
    case ownSheet
    case insideSettings
}

@Suite("Disconnect confirmation", .serialized)
@MainActor
struct DisconnectConfirmationTests {
    @Test(arguments: AppsRoute.allCases)
    func disconnectingFromAnAppsDetailsAsksFirst(route: AppsRoute) async throws {
        let model = try setupRouteModel([], rpc: ConnectedAppGateway())
        await model.reload()
        let window = try hosting(model, route)
        defer { window.isHidden = true }
        try await Task.sleep(for: .seconds(1))
        let app = try #require(model.catalog.apps.first { $0.id == "connector:notion" })
        model.openDetails(app)
        try await Task.sleep(for: .seconds(2))
        #expect(window.rootViewController?.presentedViewController == nil)
        try #require(model.detailsModel(appID: app.id)).disconnect()
        for _ in 0..<50 where !(window.rootViewController?.presentedViewController is UIAlertController) {
            try await Task.sleep(for: .milliseconds(100))
        }
        let alert = try #require(window.rootViewController?.presentedViewController as? UIAlertController)
        #expect(alert.title == DisconnectCopy(.app(app), botName: model.botName).title)
    }

    private func hosting(_ model: ConnectAppsModel, _ route: AppsRoute) throws -> UIWindow {
        let roster = try rebuildRoster()
        let dependencies = AppsDependencies(
            connection: roster.connection,
            hostPool: DeviceHostPool(connection: roster.connection, consent: DevicePermissionPresenter(botName: { $0 })), roster: roster
        )
        let signIn = ServiceSignInCenter(call: { _, _ in throw ConnectAppsError.unavailable }, openBrowser: { _ in })
        let screen = Group {
            switch route {
            case .ownSheet:
                ConnectAppsScreen(model: model, close: {}, header: { _ in EmptyView() })
            case .insideSettings:
                NavigationStack {
                    Color.clear.navigationDestination(isPresented: .constant(true)) {
                        ConnectAppsScreen(model: model, close: nil, header: { _ in EmptyView() })
                    }
                }
            }
        }
        let scene = try #require(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: screen.environment(dependencies).environment(signIn))
        window.makeKeyAndVisible()
        return window
    }
}
#endif
