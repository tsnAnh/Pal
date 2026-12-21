#if os(macOS)
import PalDesign
import SwiftUI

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
#endif
