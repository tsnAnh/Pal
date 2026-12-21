#if os(macOS)
import PalDesign
import SwiftUI

struct MacChangePasswordSheet: View {
    let hub: SettingsHub
    let close: () -> Void

    @LazyState private var model: ChangePasswordModel
    @FocusState private var focus: ChangePasswordField?

    init(hub: SettingsHub, connection: ConnectionModel, close: @escaping () -> Void) {
        self.hub = hub
        self.close = close
        _model = LazyState { ChangePasswordModel(connection: connection) }
    }

    var body: some View {
        MacBotFormPanel(title: "Change password") {
            ChangePasswordForm(model: model, focus: $focus, submit: submit)
                .padding(.horizontal, 20)
                .padding(.top, 8)
                .padding(.bottom, 20)
        } footer: {
            MacModalActions(
                isBusy: model.isSubmitting,
                canConfirm: model.canSubmit,
                confirmTitle: "Change password",
                busyTitle: "Changing password…",
                cancelIdentifier: "changePasswordCancel",
                confirmIdentifier: "changePasswordSubmit",
                onCancel: close,
                onConfirm: submit
            )
        }
        .onDisappear { model.discard() }
        .palEscapePolicy(EscapePolicy(blocking: .inFlight, when: model.isSubmitting))
    }

    private func submit() {
        guard model.canSubmit else { return }
        let model = model
        let hub = hub
        let close = close
        Task {
            guard await model.submit() else { return }
            close()
            hub.message = ChangePasswordCopy.changed
        }
    }
}
#endif
