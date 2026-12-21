#if os(iOS)
import PalDesign
import SwiftUI

struct ChangePasswordScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: ChangePasswordModel
    @FocusState private var focus: ChangePasswordField?

    init(hub: SettingsHub, connection: ConnectionModel, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { ChangePasswordModel(connection: connection) }
    }

    var body: some View {
        SettingsPage(title: ChangePasswordCopy.title, identifier: "changePasswordScreen", back: back) {
            ChangePasswordForm(model: model, focus: $focus, submit: submit)
        }
        .sheetBottomAction(keyboardUp: focus != nil) {
            SheetBottomButton(
                model.isSubmitting ? ChangePasswordCopy.changing : ChangePasswordCopy.title,
                isBusy: model.isSubmitting, isEnabled: model.canSubmit, accessibilityIdentifier: "changePasswordSubmit",
                action: submit
            )
        }
        .onDisappear { model.discard() }
    }

    private func submit() {
        guard model.canSubmit else { return }
        focus = nil
        let model = model
        let hub = hub
        let back = back
        Task {
            guard await model.submit() else { return }
            back()
            hub.message = ChangePasswordCopy.changed
        }
    }
}
#endif
