import Foundation
import PalConnect

struct ConnectorIssue: Equatable {
    enum Fix: Equatable {
        case retry
        case close
    }

    let title: String
    let cause: String
    let actionTitle: String
    let symbol: String
    let fix: Fix

    init(status: SetupStatus) {
        title = status.title
        cause = status.reason
        actionTitle = status.actionTitle
        symbol = status.symbol
        fix = status.kind == .forbidden ? .close : .retry
    }

    init(reason: String, appName: String) {
        title = String(localized: "Couldn't connect \(appName)")
        cause = reason
        actionTitle = String(localized: "Try again")
        symbol = "exclamationmark.triangle"
        fix = .retry
    }
}

enum ConnectorStatus {
    case note
    case signingIn(McpSignInController)
    case failed(ConnectorIssue)
    case none
}

extension ConnectorDetailsModel {
    var signIn: McpSignInController? {
        guard let controller = parent.mcpSignIn, controller.app.id == appID, parent.showsInline(controller) else { return nil }
        return controller
    }

    var status: ConnectorStatus {
        if let controller = signIn {
            switch controller.phase {
            case .failed(let status): return .failed(ConnectorIssue(status: status))
            case .dismissed: return isConnected ? .none : .note
            case .inBrowser, .pasteAddress, .waitingForAdmin, .signedIn: return .signingIn(controller)
            }
        }
        if !isConnected, let reason = parent.failures[appID] { return .failed(ConnectorIssue(reason: reason, appName: current.name)) }
        return isConnected ? .none : .note
    }

    var signInInProgress: Bool {
        if case .signingIn = status { return true }
        return false
    }

    var isWorking: Bool {
        if case .signingIn = status { return true }
        return isBusy
    }

    var subline: String {
        let rows = ConnectorInformation.rows(for: current)
        let parts = [ConnectorInformationRow.Kind.category, .signInMethod].compactMap { kind in rows.first { $0.kind == kind }?.value }
        return parts.joined(separator: " · ")
    }

    func fix(_ failure: ConnectorIssue) {
        switch failure.fix {
        case .close:
            Task { await endSignIn() }
        case .retry:
            if let controller = signIn {
                Task { await controller.retry() }
            } else {
                parent.failures[appID] = nil
                connect()
            }
        }
    }

    func endSignIn() async {
        guard let controller = signIn else {
            parent.failures[appID] = nil
            return
        }
        parent.mcpSignIn = nil
        await controller.cancel()
        await reloadAll()
    }

    func signInPhaseChanged(_ phase: McpSignInPhase?) {
        guard phase == .dismissed || phase == .signedIn else { return }
        Task { await endSignIn() }
    }
}
