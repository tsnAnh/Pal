import PalConnect
import PalDesign
import SwiftUI

struct OnePasswordConnectedContent: View {
    let details: ConnectorDetailsModel
    let model: OnePasswordModel
    let connected: OnePasswordModel.Connected

    @Environment(\.detailsMargin) private var margin

    var body: some View {
        VStack(spacing: 6) {
            ConnectorLogoTile(app: details.current, size: ConnectMetrics.heroTileSize, radius: ConnectMetrics.heroTileRadius)
                .padding(.bottom, 6)
            Text(details.current.name)
                .font(.ramp(iOS: .title2, mac: .title2, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("connectorDetailsName")
            Text(connected.status.connectedLine())
                .font(.subheadline)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
                .accessibilityIdentifier("connectorDetailsSubline")
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, margin)
        .padding(.top, 8)
        ConnectorDetailsSection(title: String(localized: "What it can do", table: "OnePassword"), identifier: "onePasswordActions") {
            ConnectorDetailsCard {
                ForEach(OnePasswordAction.allCases, id: \.self) { action in
                    if let mode = connected.modes[action] {
                        if action != OnePasswordAction.allCases.first { ConnectorDetailsDivider() }
                        actionRow(action, mode: mode)
                    }
                }
            }
        }
        if model.saveFailed {
            ConnectorDetailsFootnote(
                text: String(localized: "Couldn’t change that setting. Try again.", table: "OnePassword"), identifier: "onePasswordSaveFailed"
            )
        }
        if details.parent.supportsAccess {
            ConnectorAccessCard(parent: details.parent, connector: OnePasswordModel.slug)
        }
        if connected.status.readOnly {
            ConnectorDetailsFootnote(
                text: String(localized: """
                    This token can only read, so new accounts are saved in the Pal vault. To save them in 1Password, \
                    create a service account with read and write access.
                    """, table: "OnePassword"),
                identifier: "onePasswordReadOnly", solo: true
            )
        }
        Button { details.disconnect() } label: {
            Text("Disconnect", tableName: "OnePassword")
                .frame(maxWidth: ConnectMetrics.inkButtonWidth, minHeight: ConnectMetrics.inkButtonHeight)
        }
        .glassButtonStyle()
        .disabled(details.isBusy)
        .accessibilityIdentifier("connectorDetailsDisconnect")
        .frame(maxWidth: .infinity)
        .padding(.horizontal, margin)
        .padding(.top, ConnectMetrics.detailSectionTop)
    }

    private func actionRow(_ action: OnePasswordAction, mode: OnePasswordMode) -> some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(action.title)
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                if let help = action.help {
                    Text(help)
                        .font(ConnectRowMetrics.subtitleFont)
                        .foregroundStyle(PalTokens.textSecondary)
                        .accessibilityIdentifier("onePasswordHelp-\(action.rawValue)")
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Menu {
                ForEach(OnePasswordMode.allCases, id: \.self) { option in
                    Button { Task { await model.setMode(option, for: action) } } label: {
                        if option == mode {
                            Label(option.title, palIcon: "checkmark")
                        } else {
                            Text(option.title)
                        }
                    }
                    .accessibilityIdentifier("onePasswordMode-\(action.rawValue)-\(option.rawValue)")
                }
            } label: {
                HStack(spacing: 5) {
                    Text(mode.title)
                    PalIcon("chevron.down", ink: .secondary).font(.ramp(iOS: .caption2, mac: .caption, weight: .semibold))
                }
                .font(.ramp(iOS: .subheadline, mac: .body))
                .foregroundStyle(PalTokens.textSecondary)
                .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
            .disabled(model.isSaving)
            .accessibilityLabel(Text(action.title))
            .accessibilityValue(Text(mode.title))
            .accessibilityIdentifier("onePasswordMode-\(action.rawValue)")
        }
        .padding(.horizontal, ConnectMetrics.cardRowInset)
        .padding(.vertical, 8)
        .frame(minHeight: ConnectMetrics.infoRowMinHeight)
    }
}
