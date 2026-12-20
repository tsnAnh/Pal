import PalConnect
import PalDesign
import SwiftUI

struct ProfileConnectedApps: View {
    let apps: [BotConnectedApp]
    let open: (BotConnectedApp) -> Void

    var body: some View {
        if !apps.isEmpty {
            VStack(spacing: 0) {
                SectionCaption(String(localized: "Connected apps"), accessibilityIdentifier: "profileAppsCaption")
                    .padding(.bottom, ProfileMetrics.captionToCard)
                GroupedCard(accessibilityIdentifier: "profileAppsCard") {
                    ForEach(apps) { app in
                        ProfileAppRow(app: app) { open(app) }
                            .zoomSource(.connectApp(id: app.id))
                    }
                }
            }
        }
    }
}

private struct ProfileAppRow: View {
    let app: BotConnectedApp
    let open: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    private var expired: Bool { app.health == .signInExpired }

    var body: some View {
        Group {
            if expired {
                arrangement {
                    label
                    Button("Sign in", action: open)
                        .glassButtonStyle()
                        .accessibilityIdentifier("profileAppSignIn-\(app.id)")
                }
                .accessibilityElement(children: .contain)
            } else {
                Button(action: open) {
                    HStack(spacing: ProfileMetrics.appTileGap) {
                        label
                        PalIcon("chevron.right", ink: .tertiary)
                            .font(.subheadline)
                            .accessibilityHidden(true)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, ProfileMetrics.appRowPadding)
        .frame(maxWidth: .infinity, minHeight: ProfileMetrics.appRowMinHeight, alignment: .leading)
        .accessibilityIdentifier("profileApp-\(app.id)")
    }

    private var arrangement: AnyLayout {
        typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
            : AnyLayout(HStackLayout(spacing: ProfileMetrics.appTileGap))
    }

    private var label: some View {
        HStack(spacing: ProfileMetrics.appTileGap) {
            ConnectorLogoTile(app: app.app, size: ProfileMetrics.appTile, radius: ProfileMetrics.appTileRadius)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(app.app.name)
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                Text(expired ? String(localized: "Sign-in expired") : app.line)
                    .font(.subheadline)
                    .foregroundStyle(expired ? Color(theme.palette.destructive) : PalTokens.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }
}
