import PalBotProfile
import PalDesign
import SwiftUI

struct ProviderAddressRows: View {
    let provider: ModelProvider
    let model: ModelProvidersModel
    let key: String

    @Environment(\.hermesTheme) private var theme

    private var isWorking: Bool { model.isWorking(provider.id) }

    var body: some View {
        VStack(spacing: 0) {
            ProviderDivider()
            field
            if model.addressIsDirty(for: provider) {
                ProviderDivider()
                ProviderTextButton(
                    title: model.status(of: provider.id) == .working(.savingAddress) ? "Saving…" : "Save address",
                    leadingInset: ProviderRowMetrics.textColumnInset, identifier: "\(key)-address-save"
                ) { Task { await model.saveAddress(provider) } }
                .disabled(isWorking)
            }
            if provider.baseURL != nil {
                ProviderDivider()
                ProviderTextButton(
                    title: "Use default address", leadingInset: ProviderRowMetrics.textColumnInset, identifier: "\(key)-address-default"
                ) { Task { await model.useDefaultAddress(provider) } }
                .disabled(isWorking)
            }
        }
    }

    private var field: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Address")
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
            PalTextField(
                "Address",
                text: Binding(get: { model.address(for: provider) }, set: { model.setAddress($0, for: provider) }),
                prompt: Text(provider.defaultBaseURL ?? "Address")
            )
            .urlEntry()
            .submitLabel(.done)
            .hermesText(.rowTitle)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .onSubmit { Task { await model.saveAddress(provider) } }
            .disabled(isWorking)
            .accessibilityLabel(Text("Address"))
            .accessibilityIdentifier("\(key)-address")
        }
        .padding(.leading, ProviderRowMetrics.textColumnInset)
        .padding(.trailing, SettingsSurface.rowInset)
        .padding(.vertical, SettingsSurface.rowVerticalPadding)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
