#if os(macOS)
import PalDesign
import SwiftUI

struct MacAccountSection: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    var body: some View {
        MacSectionPage(destination: .account) {
            MacAccountCard(hub: hub, connection: connection)
        }
    }
}

struct MacAccountSummary: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    @State private var confirmingSignOut = false

    private var accountName: String { connection.userName.isEmpty ? String(localized: "Account") : connection.userName }

    var body: some View {
        MacGroup(title: "Account") {
            MacCard(identifier: "settingsAccountCard") {
                HStack(spacing: 12) {
                    InitialAvatar(initial: hub.owner.initial(fallback: connection.userInitial), diameter: 32, photo: hub.owner.photo)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(accountName)
                            .font(.body.weight(.semibold))
                            .foregroundStyle(PalTokens.textPrimary)
                            .lineLimit(1)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(Text(verbatim: accountName))
                            .accessibilityIdentifier("settingsAccountRow")
                        if !connection.gatewayHost.isEmpty {
                            Text(connection.gatewayHost)
                                .font(.subheadline)
                                .foregroundStyle(PalTokens.textSecondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .accessibilityIdentifier("settingsAccountHost")
                        }
                    }
                    Spacer(minLength: 8)
                    Button("Sign Out") { confirmingSignOut = true }
                        .glassButtonStyle()
                        .accessibilityIdentifier("settingsSignOutRow")
                }
                .padding(.horizontal, 13)
                .padding(.vertical, 6)
            }
        }
        .macConfirm(isPresented: $confirmingSignOut) {
            MacDialogContent(String(localized: "Sign out of Pal on this device?"), actions: [
                MacDialogAction("Sign Out", role: .destructive) { Task { await connection.signOut() } },
                MacDialogAction("Cancel", role: .cancel)
            ])
        }
    }
}

struct MacAccountCard: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    @State private var confirmingSignOut = false
    @State private var confirmingAdd = false
    @State private var changingPassword = false

    private var accountName: String { connection.userName.isEmpty ? String(localized: "Account") : connection.userName }

    var body: some View {
        card
            .task { await hub.refreshPasswordChange() }
            .macSheet(isPresented: $changingPassword, size: .form) {
                MacChangePassword(hub: hub, connection: connection) { changingPassword = false }
            }
            .macConfirm(isPresented: $confirmingSignOut) {
                MacDialogContent(String(localized: "Sign out of Pal on this device?"), actions: [
                    MacDialogAction("Sign Out", role: .destructive) { Task { await connection.signOut() } },
                    MacDialogAction("Cancel", role: .cancel)
                ])
            }
            .macConfirm(isPresented: $confirmingAdd) {
                MacDialogContent(String(localized: "Signing in with another account replaces this one on this device."), actions: [
                    MacDialogAction("Continue", role: .destructive) { Task { await connection.signOut() } },
                    MacDialogAction("Cancel", role: .cancel)
                ])
            }
    }

    private var card: some View {
        MacGroup(title: "Account") {
            MacCard(identifier: "settingsAccountCard") {
                HStack(spacing: 12) {
                    InitialAvatar(initial: hub.owner.initial(fallback: connection.userInitial), diameter: 40, photo: hub.owner.photo)
                    HStack(spacing: 6) {
                        Text(accountName)
                            .font(.body.weight(.medium))
                            .foregroundStyle(PalTokens.textPrimary)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(Text(verbatim: accountName))
                            .accessibilityIdentifier("settingsAccountRow")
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
                    Spacer()
                    PalGlassContainer(spacing: 6) {
                        HStack(spacing: 6) {
                            Button("Add account") { confirmingAdd = true }
                                .glassButtonStyle()
                                .accessibilityIdentifier("accountAddRow")
                            Button("Sign Out") { confirmingSignOut = true }
                                .glassButtonStyle()
                                .accessibilityIdentifier("settingsSignOutRow")
                        }
                    }
                }
                .padding(.horizontal, 15)
                .padding(.vertical, 14)
                if hub.canChangePassword {
                    MacRow(title: String(localized: "Password"), identifier: "settingsPasswordRow") {
                        Button(String(localized: "Change password…")) { changingPassword = true }
                            .glassButtonStyle()
                            .accessibilityIdentifier("macChangePasswordButton")
                    }
                    .padding(.horizontal, 2)
                }
            }
        }
    }
}
#endif
