import SwiftUI

struct SettingsAppsHost: View {
    let hub: SettingsHub
    let hostPool: DeviceHostPool
    let back: () -> Void

    var body: some View {
        ModelHost {
            ConnectAppsModel(
                connection: hub.connection,
                pool: hostPool,
                profile: nil,
                botName: hub.roster.displayName(forProfile: nil),
                browser: WebAuthenticationBrowser(),
                bots: hub.roster.customConnectorBots,
                currentBot: hub.roster.currentBotName(forProfile: nil)
            )
        } content: { model in
            ConnectAppsScreen(model: model, focus: nil, close: back)
        }
        #if os(iOS)
        .toolbar(.hidden, for: .navigationBar)
        #endif
    }
}
