#if os(macOS)
import PalConnect
import PalDesign
import SwiftUI

struct InspectorAppsSection: View {
    let profile: BotProfileModel
    let suggestions: ConnectedServicesModel
    let router: AppRouter
    let first: Bool

    var body: some View {
        if !suggestions.apps.isEmpty {
            InspectorSection(title: String(localized: "Connected apps"), identifier: "inspectorApps", first: first) {
                ForEach(suggestions.apps) { app in
                    InspectorAppRow(app: app, botName: profile.displayName) {
                        router.presentConnectApps(profile: profile.botName, focus: app.id)
                    }
                }
            }
        }
    }
}

private struct InspectorAppRow: View {
    let app: BotConnectedApp
    let botName: String
    let open: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        switch app.health {
        case .connected:
            InspectorRow(identifier: "profileApp-\(app.id)", action: open) {
                tile
                InspectorRowText(title: app.app.name, subtitle: app.line)
            }
        case .signInExpired:
            InspectorRow(identifier: "profileApp-\(app.id)", action: nil) {
                tile
                VStack(alignment: .leading, spacing: 1) {
                    Text(app.app.name).font(.body).foregroundStyle(PalTokens.textPrimary)
                    Text("Sign-in expired. \(botName) can’t use \(app.app.name).")
                        .font(.subheadline)
                        .foregroundStyle(Color(theme.palette.destructive))
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Button("Sign in", action: open)
                    .glassButtonStyle()
                    .accessibilityIdentifier("profileAppSignIn-\(app.id)")
            }
        }
    }

    private var tile: some View {
        ConnectorLogoTile(app: app.app, size: InspectorAppRow.tileSize, radius: InspectorAppRow.tileRadius)
            .accessibilityHidden(true)
    }

    private static let tileSize: CGFloat = 20
    private static let tileRadius: CGFloat = 6
}
#endif
