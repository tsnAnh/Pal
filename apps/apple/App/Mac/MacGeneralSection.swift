#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct MacGeneralSection: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let open: (SettingsDestination) -> Void

    init(hub: SettingsHub, connection: ConnectionModel, open: @escaping (SettingsDestination) -> Void) {
        self.hub = hub
        self.connection = connection
        self.open = open
    }

    var body: some View {
        MacSectionPage(destination: .general) {
            MacAccountSummary(hub: hub, connection: connection)
            SettingsTilesGrid(hub: hub, open: open)
            MacAboutYouCard(hub: hub)
            MacGroup(title: "Appearance") { AppearanceContent() }
            MacTimeZoneGroup(hub: hub)
            MacGroup(title: "Data sharing") { DataSharingSection(hub: hub) }
        }
    }
}

#endif
