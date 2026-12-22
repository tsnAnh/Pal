#if os(iOS)
import PalDesign
import SwiftUI

struct AccountIdentitySection: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let open: (SettingsDestination) -> Void
    let addAccount: () -> Void

    private var owner: OwnerProfile { hub.owner }

    var body: some View {
        AccountPhotoHero(hub: hub, connection: connection)
        if hub.canChangePassword {
            SettingsCard(identifier: "accountPasswordCard") {
                LeadingSettingsRow(
                    title: String(localized: "Change password"), trailing: .chevron, leadingSpacing: 14,
                    accessibilityIdentifier: "accountChangePasswordRow",
                    action: { open(.changePassword) },
                    leading: { PalIconTile("lock") }
                )
            }
        }
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SectionCaption("Switch Account", accessibilityIdentifier: "accountSwitchCaption")
            SettingsCard(identifier: "accountSwitchCard") {
                LeadingSettingsRow(
                    title: connection.accountDisplayName, subtitle: connection.gatewayHost.isEmpty ? nil : connection.gatewayHost,
                    leadingSpacing: 12, accessibilityIdentifier: "accountSwitchCurrent",
                    leading: { InitialAvatar(initial: owner.initial(fallback: connection.userInitial), diameter: 30, photo: owner.photo) }
                )
                .overlay(alignment: .trailing) {
                    PalIcon("checkmark")
                        .font(.callout.weight(.semibold))
                        .padding(.trailing, PalMetrics.rowInset)
                        .accessibilityHidden(true)
                }
                .contextMenu {
                    if !connection.userName.isEmpty {
                        Button { Pasteboard.string = connection.userName } label: {
                            Label("Copy account name", palIcon: "doc.on.doc")
                        }
                        .accessibilityIdentifier("settingsAccountCopy")
                    }
                }
                LeadingSettingsRow(
                    title: String(localized: "Add Account"), leadingSpacing: 12, accessibilityIdentifier: "accountAddRow",
                    action: addAccount,
                    leading: { PalIconTile("plus") }
                )
            }
        }
    }
}
#endif
