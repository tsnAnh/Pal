import PalBotProfile
import PalDesign
import PalDevice
import SwiftUI

private struct ProviderSignInTracking: ViewModifier {
    let model: ModelProvidersModel

    @Environment(ServiceSignInCenter.self) private var signIn

    func body(content: Content) -> some View {
        content.onChange(of: signIn.lastResolution) { _, resolution in
            guard let resolution else { return }
            Task {
                await model.signInResolved(
                    requestID: resolution.requestID, service: resolution.service, outcome: resolution.outcome, reason: resolution.reason)
            }
        }
    }
}

private struct ProviderRemovalConfirmation: ViewModifier {
    let model: ModelProvidersModel

    func body(content: Content) -> some View {
        content.macConfirm(item: Binding(get: { model.pendingRemoval }, set: { model.pendingRemoval = $0 })) { provider in
            MacDialogContent(
                String(localized: "Remove \(provider.name)?"),
                message: provider.scope == .account
                    ? String(localized: "This sign-in is shared by all your bots. Bots that use \(provider.name) stop working until you connect it again.")
                    : String(localized: "Bots that use \(provider.name) stop working until you connect it again."),
                actions: [
                    MacDialogAction("Remove", role: .destructive, identifier: "modelProviderRemoveConfirm") { Task { await model.remove(provider) } },
                    MacDialogAction("Cancel", role: .cancel) { model.pendingRemoval = nil },
                ]
            )
        }
    }
}

extension View {
    func tracksProviderSignIns(_ model: ModelProvidersModel) -> some View {
        modifier(ProviderSignInTracking(model: model))
    }

    func providerRemovalConfirmation(_ model: ModelProvidersModel) -> some View {
        modifier(ProviderRemovalConfirmation(model: model))
    }
}
