#if os(macOS)
import PalConnect
import PalDesign
import SwiftUI

struct AppsMacRoot<Header: View>: View {
    @Bindable var model: ConnectAppsModel
    let reservesCloseButton: Bool
    let header: (CGFloat) -> Header

    var body: some View {
        if let connector = model.customConnector {
            customConnectorChrome(connector)
        } else if let route = model.openDetailsRoute, let details = model.detailsModel(appID: route.appID) {
            ConnectorDetailsScreen(model: details) { model.closeDetails() }
        } else {
            list
        }
    }

    private var list: some View {
        VStack(spacing: 0) {
            switch model.navigation.screen {
            case .apps:
                AppsWorkbench(model: model, reservesCloseButton: reservesCloseButton, header: header)
            case .installed:
                installed
            }
        }
        .preference(key: MacPanelCloseKey.self, value: MacPanelCloseOverride(hidden: !model.navigation.showsPanelClose))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectApps")
    }

    private var installed: some View {
        VStack(spacing: 0) {
            ConnectMacTitleBar(title: String(localized: "Apps")) { EmptyView() }
            AppsInstalledList(model: model)
        }
        .overlay(alignment: .topLeading) {
            SheetGlassButton(leading: .back, clear: true, accessibilityIdentifier: "connectAppsInstalledBack") { model.leaveInstalled() }
                .padding(.top, PalMetrics.macPanelCloseTopInset)
                .padding(.leading, PalMetrics.macPanelCloseLeadingInset)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectAppsInstalled")
    }

    private func customConnectorChrome(_ connector: CustomConnectorModel) -> some View {
        VStack(spacing: 0) {
            Color.clear.frame(height: MacMetrics.topBarHeight)
            CustomConnectorForm(model: connector, style: .mac) { Task { await model.leaveCustomConnector() } }
        }
        .overlay(alignment: .topLeading) {
            SheetGlassButton(leading: .back, clear: true, accessibilityIdentifier: "customConnectorBackButton") {
                Task { await model.leaveCustomConnector() }
            }
            .padding(.top, PalMetrics.macPanelCloseTopInset)
            .padding(.leading, PalMetrics.macPanelCloseLeadingInset)
        }
        .preference(key: MacPanelCloseKey.self, value: MacPanelCloseOverride(hidden: true))
    }
}

struct ConnectMacTitleBar<Trailing: View>: View {
    let title: String
    @ViewBuilder let trailing: Trailing

    var body: some View {
        ZStack {
            Text(title)
                .font(ConnectMetrics.paneTitleFont)
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
                .accessibilityAddTraits(.isHeader)
                .padding(.horizontal, PalMetrics.macPanelTitleClearance + 90)
            HStack {
                Spacer(minLength: 0)
                trailing
            }
        }
        .padding(.horizontal, PalMetrics.cardGap)
        .frame(maxWidth: .infinity)
        .frame(height: MacMetrics.topBarHeight)
    }
}
#endif
