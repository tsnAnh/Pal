#if os(macOS)
import PalDesign
import SwiftUI

struct AccountIdentitySection: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let open: (SettingsDestination) -> Void
    let addAccount: () -> Void

    @State private var changingPassword = false

    var body: some View {
        VStack(alignment: .leading, spacing: SettingsColumnMetrics.gap) {
            SettingsCard(identifier: "accountCurrentCard") {
                HStack(spacing: 14) {
                    InitialAvatar(initial: hub.owner.initial(fallback: connection.userInitial), diameter: 64, photo: hub.owner.photo)
                    VStack(alignment: .leading, spacing: 2) {
                        nameRow
                        if !connection.gatewayHost.isEmpty {
                            Text(connection.gatewayHost)
                                .font(.subheadline)
                                .foregroundStyle(PalTokens.textSecondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .accessibilityIdentifier("accountHost")
                        }
                    }
                    Spacer(minLength: 8)
                    Button(String(localized: "Add account"), action: addAccount)
                        .glassButtonStyle()
                        .accessibilityIdentifier("accountAddRow")
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
            }
            if hub.canChangePassword {
                SettingsCard(identifier: "accountPasswordCard") {
                    HStack(spacing: 12) {
                        PalIconTile("lock")
                        Text("Password")
                            .font(.body)
                            .foregroundStyle(PalTokens.textPrimary)
                        Spacer(minLength: 8)
                        Button(String(localized: "Change password…")) { changingPassword = true }
                            .glassButtonStyle()
                            .accessibilityIdentifier("macChangePasswordButton")
                    }
                    .padding(.horizontal, SettingsSurface.rowInset)
                    .padding(.vertical, 4)
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("settingsPasswordRow")
                }
            }
        }
        .macSheet(isPresented: $changingPassword, size: .form) {
            MacChangePasswordSheet(hub: hub, connection: connection) { changingPassword = false }
        }
    }

    private var nameRow: some View {
        HStack(spacing: 6) {
            Text(connection.accountDisplayName)
                .font(.body.weight(.semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
                .accessibilityIdentifier("accountCurrentRow")
            if !connection.userName.isEmpty {
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(connection.userName, forType: .string)
                } label: {
                    PalIcon("doc.on.doc", ink: .secondary)
                        .font(.caption)
                        .frame(width: 18, height: 18)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(String(localized: "Copy"))
                .accessibilityLabel(Text("Copy account name"))
                .accessibilityIdentifier("settingsAccountCopy")
            }
        }
    }
}
#endif
