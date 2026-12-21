import PalBotProfile
import PalDesign
import SwiftUI

struct ProviderGroupSection: View {
    let section: ModelProviderSection
    let model: ModelProvidersModel

    @Environment(\.hermesTheme) private var theme

    private var showsLess: Bool {
        section.group == .onHost && model.showsAllOnHost && section.providers.count > 1 && model.query.isEmpty
    }

    var body: some View {
        let group = section.group.rawValue
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SettingsCaption(section.group.title, identifier: "modelProviders-\(group)")
            SettingsRows(identifier: "modelProvidersCard-\(group)") {
                if section.providers.isEmpty {
                    SettingsPlaceholderRow(ModelProvidersModel.emptyConnectedText, identifier: "modelProvidersEmptyConnected")
                }
                ForEach(section.providers) { provider in
                    ModelProviderRow(provider: provider, face: model.presentation(of: provider), group: section.group, model: model)
                }
                if section.hiddenCount > 0 {
                    ProviderTextButton(title: String(localized: "Show \(section.hiddenCount) more"), identifier: "modelProviders-showMore") {
                        model.showsAllOnHost = true
                    }
                } else if showsLess {
                    ProviderTextButton(title: String(localized: "Show less"), identifier: "modelProviders-showLess") {
                        model.showsAllOnHost = false
                    }
                }
            }
        }
    }
}
