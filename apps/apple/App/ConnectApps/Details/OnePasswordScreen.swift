import PalConnect
import PalDesign
import PalProtocol
import SwiftUI

extension OnePasswordStatus {
    func connectedLine(bundle: Bundle = .main) -> String {
        let names = vaults.map(\.name).joined(separator: ", ")
        if let items { return String(localized: "Connected · vault \(names), \(items) items", table: "OnePassword", bundle: bundle) }
        return String(localized: "Connected · vault \(names)", table: "OnePassword", bundle: bundle)
    }
}

struct OnePasswordScreen: View {
    let details: ConnectorDetailsModel
    let model: OnePasswordModel

    @State private var token = ""
    @Environment(\.detailsMargin) private var margin
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                switch model.phase {
                case .loading: ProgressView().frame(maxWidth: .infinity).padding(.top, PalMetrics.cardGap)
                case .setup(let setup): setupContent(setup)
                case .connected(let connected): OnePasswordConnectedContent(details: details, model: model, connected: connected)
                case .failed(let failure): failedContent(failure)
                }
            }
            .padding(.bottom, PalMetrics.cardGap)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    @ViewBuilder
    private func setupContent(_ setup: OnePasswordModel.Setup) -> some View {
        ConnectorDetailsSection(
            title: String(localized: "Step \(setup.step.rawValue) of \(2)", table: "OnePassword"), identifier: "onePasswordStep"
        ) {
            ConnectorDetailsCard {
                switch setup.step {
                case .vault: vaultRows
                case .token: tokenRows(setup)
                }
            }
        }
        if let failure = setup.failure {
            notice(failure.message, detail: failure.detail, isError: failure == .rejectedToken)
        } else if setup.cliMissing {
            notice(OnePasswordFailure.missingCLI.message)
        } else if setup.reconnect {
            notice(String(localized: "1Password no longer accepts the saved token. Create a new one and paste it here.", table: "OnePassword"))
        }
        switch setup.step {
        case .vault: vaultButtons
        case .token: tokenButton(setup)
        }
    }

    @ViewBuilder
    private var vaultRows: some View {
        stepHeader(1, title: String(localized: "Create a vault and token in 1Password", table: "OnePassword"), subtitle: nil)
        instruction(String(localized: """
            Make a vault for your bots in 1Password, or pick one you already have. 1Password does not let a \
            token read your Personal, Private or Employee vault, or the default Shared vault.
            """, table: "OnePassword"))
        instruction(String(localized: "Create a Service Account named Pal, choose that vault, and turn on read and write access.", table: "OnePassword"))
        instruction(String(localized: "Copy the token 1Password shows.", table: "OnePassword"))
    }

    private var setupLink: URL? {
        guard case .catalog(let entry) = details.current.source else { return nil }
        return entry.setupGuide?.steps.first?.links.first?.url
    }

    private var vaultButtons: some View {
        VStack(spacing: 8) {
            if let setupLink {
                Button { ExternalLink.open(setupLink) } label: {
                    Text("Open 1Password", tableName: "OnePassword")
                        .frame(maxWidth: .infinity, minHeight: ConnectMetrics.inkButtonHeight)
                }
                .glassButtonStyle()
                .accessibilityIdentifier("onePasswordOpen")
            }
            ConnectorInkButton(
                title: String(localized: "Continue", table: "OnePassword"), identifier: "onePasswordContinue", fills: true
            ) { model.advance() }
        }
        .padding(.horizontal, margin)
        .padding(.top, 14)
    }

    @ViewBuilder
    private func tokenRows(_ setup: OnePasswordModel.Setup) -> some View {
        stepHeader(
            2, title: String(localized: "Paste token", table: "OnePassword"),
            subtitle: String(localized: "1Password shows the token only once. It starts with ops_", table: "OnePassword")
        )
        ConnectorDetailsDivider()
        SecretField(String(localized: "Token", table: "OnePassword"), text: $token, identifier: "onePasswordToken")
            .onSubmit { check() }
            .disabled(setup.isChecking)
            .padding(.horizontal, ConnectMetrics.cardRowInset)
            .frame(minHeight: ConnectMetrics.infoRowMinHeight)
    }

    private func tokenButton(_ setup: OnePasswordModel.Setup) -> some View {
        let title = if setup.isChecking {
            String(localized: "Checking with 1Password", table: "OnePassword")
        } else if setup.failure == .rejectedToken {
            String(localized: "Check again", table: "OnePassword")
        } else {
            String(localized: "Check and connect", table: "OnePassword")
        }
        return VStack(alignment: .leading, spacing: 14) {
            ConnectorDetailsFootnote(
                text: String(localized: "Kept safely on your Pal server. It never shows in chat, and bots don’t see the token.", table: "OnePassword"),
                identifier: "onePasswordTokenFootnote"
            )
            ConnectorInkButton(
                title: title, identifier: "onePasswordCheck", isBusy: setup.isChecking, fills: true, keepsInkWhileBusy: true
            ) { check() }
                .disabled(token.isEmpty)
                .padding(.horizontal, margin)
        }
    }

    private func check() {
        let value = SecretString(token.trimmingCharacters(in: .whitespacesAndNewlines))
        Task {
            if await model.check(value) { token = "" }
        }
    }

    private func stepHeader(_ number: Int, title: String, subtitle: String?) -> some View {
        HStack(spacing: 12) {
            Text(verbatim: "\(number)")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .frame(width: 24, height: 24)
                .background(PalTokens.control, in: Circle())
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                if let subtitle {
                    Text(subtitle)
                        .font(ConnectRowMetrics.subtitleFont)
                        .foregroundStyle(PalTokens.textSecondary)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, ConnectMetrics.cardRowInset)
        .padding(.vertical, 12)
    }

    @ViewBuilder
    private func instruction(_ text: String) -> some View {
        ConnectorDetailsDivider()
        Text(text)
            .font(.ramp(iOS: .subheadline, mac: .body))
            .foregroundStyle(PalTokens.textPrimary)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, ConnectMetrics.cardRowInset + 36)
            .padding(.trailing, ConnectMetrics.cardRowInset)
            .padding(.vertical, 12)
    }

    private func notice(_ message: String, detail: String? = nil, isError: Bool = false) -> some View {
        var text = AttributedString(message)
        if isError { text.foregroundColor = Color(theme.palette.destructive) }
        if let detail { text += AttributedString(" " + detail) }
        return ConnectorPanel(radius: ConnectMetrics.failureRadius) {
            Text(text)
                .font(.ramp(iOS: .subheadline, mac: .body))
                .foregroundStyle(PalTokens.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("onePasswordNotice")
        }
    }

    @ViewBuilder
    private func failedContent(_ failure: OnePasswordFailure) -> some View {
        notice(failure.message)
        Button { Task { await model.load() } } label: {
            Text("Try again", tableName: "OnePassword")
        }
        .glassButtonStyle()
        .accessibilityIdentifier("onePasswordRetry")
        .padding(.horizontal, margin)
        .padding(.top, 14)
    }
}
