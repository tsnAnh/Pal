import PalBotProfile
import PalDesign
import SwiftUI

struct ClaudeLoginScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: ClaudeLoginModel

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { hub.claudeLoginModel() }
    }

    private var pageTitle: String {
        #if os(macOS)
        SettingsDestination.claudeLogin.sidebarTitle
        #else
        ClaudeLoginCopy.title
        #endif
    }

    var body: some View {
        SettingsPage(title: pageTitle, identifier: "claudeLoginScreen", back: back) {
            ClaudeLoginContent(model: model)
        }
        .task { await model.load() }
        .refreshable { await model.load() }
        #if os(iOS)
        .sheetBottomAction(keyboardUp: false) { pinnedAction }
        #endif
        .macSheet(
            isPresented: Binding(get: { model.entry != .closed }, set: { if !$0 { model.cancelEntry() } }),
            size: .compact
        ) { entrySheet }
        .macConfirm(isPresented: Binding(get: { model.pendingRemoval }, set: { model.pendingRemoval = $0 })) {
            MacDialogContent(
                String(localized: "Remove the Claude sign-in?"),
                message: String(localized: "Bots on your Claude plan stop working until you sign in again."),
                actions: [
                    MacDialogAction("Remove", role: .destructive, identifier: "claudeLoginRemoveConfirm") {
                        Task { await model.confirmRemoval() }
                    },
                    MacDialogAction("Cancel", role: .cancel) { model.pendingRemoval = false },
                ]
            )
        }
    }

    @ViewBuilder
    private var pinnedAction: some View {
        if let title = model.state?.actionTitle {
            SheetBottomButton(title, isBusy: false, isEnabled: !model.isRemoving, accessibilityIdentifier: "claudeLoginSignIn") {
                model.beginEntry()
            }
        }
    }

    private var entrySheet: some View {
        SecretEntryView(
            connectorName: "Claude",
            accountLabel: String(localized: "This computer"),
            purpose: ClaudeLoginCopy.purpose,
            fieldLabel: String(localized: "Claude token"),
            state: entryState,
            identifiers: SecretEntryIdentifiers(
                field: "claude-login-field", submit: "claude-login-save-button",
                cancel: "claude-login-cancel-button", status: "claude-login-status"
            ),
            onSubmit: { value in Task { await model.submit(value) } },
            onCancel: { model.cancelEntry() }
        )
        .secretEntrySheet()
    }

    private var entryState: SecretEntryState {
        switch model.entry {
        case .closed, .idle: .idle
        case .submitting: .submitting
        case .failed(let text): .failure(text)
        }
    }
}

extension SettingsHub {
    @MainActor
    func claudeLoginModel() -> ClaudeLoginModel {
        let connection = connection
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        return ClaudeLoginModel(client: ClaudeLoginClient(gateway: gateway))
    }
}
