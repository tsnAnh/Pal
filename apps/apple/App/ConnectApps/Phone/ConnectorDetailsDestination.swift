#if os(iOS)
import PalDesign
import SwiftUI

private struct ConnectorDetailsDestination: ViewModifier {
    @Bindable var model: ConnectAppsModel

    func body(content: Content) -> some View {
        content
            .navigationDestination(item: $model.details) { route in
                if let details = model.detailsModel(appID: route.appID) {
                    ConnectorDetailsScreen(model: details) { model.closeDetails() }
                        .environment(\.sheetChromeHostedInNavigation, true)
                }
            }
            .onChange(of: model.details) { model.releaseUnusedDetailsModels() }
    }
}

extension View {
    func connectorDetailsDestination(_ model: ConnectAppsModel) -> some View {
        modifier(ConnectorDetailsDestination(model: model))
    }
}
#endif
