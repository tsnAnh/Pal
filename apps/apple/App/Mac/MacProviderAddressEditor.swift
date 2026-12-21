#if os(macOS)
import PalBotProfile
import PalDesign
import SwiftUI

struct MacProviderAddressEditor: View {
    let provider: ModelProvider
    let model: ModelProvidersModel
    let dismiss: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Address")
                .font(.body.weight(.medium))
                .foregroundStyle(PalTokens.textPrimary)
            PalTextField(
                "Address",
                text: Binding(get: { model.address(for: provider) }, set: { model.setAddress($0, for: provider) }),
                prompt: Text(provider.defaultBaseURL ?? "Address")
            )
            .font(.body)
            .foregroundStyle(PalTokens.textPrimary)
            .autocorrectionDisabled()
            .padding(.horizontal, 10)
            .frame(minHeight: 28)
            .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .onSubmit(save)
            .disabled(model.isWorking(provider.id))
            .accessibilityIdentifier("modelProvider-\(provider.id)-address-field")
            HStack(spacing: 6) {
                if provider.baseURL != nil {
                    Button("Use Default") { Task { await finish { await model.useDefaultAddress(provider) } } }
                        .glassButtonStyle()
                        .disabled(model.isWorking(provider.id))
                        .accessibilityIdentifier("modelProvider-\(provider.id)-address-default")
                }
                Spacer()
                Button("Save", action: save)
                    .glassButtonStyle(prominent: true)
                    .disabled(model.isWorking(provider.id) || !model.addressIsDirty(for: provider))
                    .accessibilityIdentifier("modelProvider-\(provider.id)-address-save")
            }
        }
        .padding(14)
        .frame(width: 300)
        .palEscape(.native, dismiss: dismiss)
    }

    private func save() {
        Task { await finish { await model.saveAddress(provider) } }
    }

    private func finish(_ change: () async -> Void) async {
        await change()
        if case .succeeded = model.status(of: provider.id) { dismiss() }
    }
}
#endif
