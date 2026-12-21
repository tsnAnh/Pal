#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct MacPublicAccessSection: View {
    @LazyState private var model: WebhookRoutesModel
    @State private var adding = false

    init(hub: SettingsHub) {
        _model = LazyState { WebhookRoutesModel.make(hub: hub) }
    }

    var body: some View {
        MacSectionPage(destination: .publicAccess,
            accessory: {
                if model.canManage {
                    Button("Add address") { adding = true }
                        .glassButtonStyle(prominent: true)
                        .accessibilityIdentifier("publicAccessAddButton")
                }
            },
            content: { PublicAccessContent(model: model, adding: $adding) }
        )
        .task { await model.refresh() }
    }
}

#endif
