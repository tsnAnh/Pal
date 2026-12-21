import PalDesign
import SwiftUI

struct AccountScreen: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let open: (SettingsDestination) -> Void
    let back: () -> Void

    @State private var confirmingSignOut = false
    @State private var confirmingAdd = false

    var body: some View {
        SettingsPage(title: String(localized: "Account"), identifier: "accountScreen", back: back) {
            AccountIdentitySection(hub: hub, connection: connection, open: open, addAccount: { confirmingAdd = true })
            SettingsCard(identifier: "accountSignOutCard") {
                SettingsRow.destructive(
                    String(localized: "Sign Out"), accessibilityIdentifier: "accountSignOutRow",
                    action: { confirmingSignOut = true }
                )
            }
            #if os(macOS)
            SettingsFootnote(String(localized: "Photo and name stay in General, About you."), identifier: "accountFootnote")
            #endif
        }
        .task { await hub.refreshPasswordChange() }
        .macConfirm(isPresented: $confirmingSignOut) {
            MacDialogContent(
                String(localized: "Sign out of Pal on this device?"),
                actions: [
                    MacDialogAction("Sign Out", role: .destructive) { Task { await connection.signOut() } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
        .macConfirm(isPresented: $confirmingAdd) {
            MacDialogContent(
                String(localized: "Signing in with another account replaces this one on this device."),
                actions: [
                    MacDialogAction("Continue", role: .destructive) { Task { await connection.signOut() } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
    }
}

extension ConnectionModel {
    var accountDisplayName: String { userName.isEmpty ? String(localized: "Account") : userName }
}
