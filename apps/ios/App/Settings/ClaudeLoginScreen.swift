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

    var body: some View {
        SettingsPage(title: ClaudeLoginCopy.title, identifier: "claudeLoginScreen", back: back) {
            ClaudeLoginContent(model: model)
        }
    }
}

struct ClaudeLoginContent: View {
    let model: ClaudeLoginModel

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        content
            .task { await model.load() }
            .refreshable { await model.load() }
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
    private var content: some View {
        switch model.phase {
        case .loading:
            loading
        case .failed:
            failure
        case .ready(let state):
            ready(state)
        }
    }

    @ViewBuilder
    private var loading: some View {
        #if os(macOS)
        MacCard(identifier: "claudeLoginLoading") { MacLoading() }
        #else
        DelayedProgressView().frame(maxWidth: .infinity).padding(.top, 24).accessibilityIdentifier("claudeLoginLoading")
        #endif
    }

    @ViewBuilder
    private var failure: some View {
        #if os(macOS)
        MacFailure(message: ClaudeLoginCopy.loadFailure) { Task { await model.retry() } }
        #else
        FailureCard(message: ClaudeLoginCopy.loadFailure, identifier: "claudeLoginFailure") {
            Task { await model.retry() }
        }
        #endif
    }

    private func ready(_ state: ClaudeLoginState) -> some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            card(state)
            if let notice = model.notice {
                Text(notice)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.destructive))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset - 3)
                    .accessibilityIdentifier("claudeLoginNotice")
            }
            footnote(state.footnote)
        }
    }

    @ViewBuilder
    private func card(_ state: ClaudeLoginState) -> some View {
        #if os(macOS)
        MacCard(identifier: "claudeLoginCard") { rows(state) }
        #else
        GroupedCard(accessibilityIdentifier: "claudeLoginCard") { rows(state) }
        #endif
    }

    @ViewBuilder
    private func rows(_ state: ClaudeLoginState) -> some View {
        SettingsRow.value("Claude", value: state.headline, accessibilityIdentifier: "claudeLoginState")
        if let title = state.actionTitle {
            SettingsRow(title: title, trailing: .none, accessibilityIdentifier: "claudeLoginSignIn", action: model.beginEntry)
                .disabled(model.isRemoving)
        }
        if state.canRemove {
            SettingsRow.destructive("Remove", accessibilityIdentifier: "claudeLoginRemove") { model.pendingRemoval = true }
                .disabled(model.isRemoving)
        }
    }

    @ViewBuilder
    private func footnote(_ text: String) -> some View {
        #if os(macOS)
        MacFootnote(text: text, identifier: "claudeLoginFootnote").padding(.top, -4)
        #else
        CardFootnote(text, accessibilityIdentifier: "claudeLoginFootnote")
        #endif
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
