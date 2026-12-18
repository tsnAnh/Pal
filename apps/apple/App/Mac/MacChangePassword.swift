#if os(macOS)
import PalDesign
import SwiftUI

struct MacChangePassword: View {
    let hub: SettingsHub
    let close: () -> Void

    @LazyState private var model: ChangePasswordModel
    @Environment(\.hermesTheme) private var theme

    init(hub: SettingsHub, connection: ConnectionModel, close: @escaping () -> Void) {
        self.hub = hub
        self.close = close
        _model = LazyState { ChangePasswordModel { current, new in try await connection.changePassword(current: current, to: new) } }
    }

    var body: some View {
        @Bindable var model = model
        VStack(spacing: 0) {
            Text(ChangePasswordCopy.title)
                .font(.system(size: 13))
                .foregroundStyle(PalTokens.textPrimary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 15)
                .frame(height: 49)
                .accessibilityAddTraits(.isHeader)
            PalHairline(color: PalTokens.panelBorder)
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    field(ChangePasswordCopy.currentField, text: $model.form.current, identifier: "changePasswordCurrentField")
                    if model.currentRejected {
                        issue(ChangePasswordCopy.wrongCurrent, identifier: "changePasswordCurrentIssue")
                    }
                }
                VStack(alignment: .leading, spacing: 8) {
                    field(ChangePasswordCopy.newField, text: $model.form.new, identifier: "changePasswordNewField")
                    field(ChangePasswordCopy.confirmField, text: $model.form.confirmation, identifier: "changePasswordConfirmField")
                    newPasswordHint
                }
                if let failure = model.failure {
                    issue(failure, identifier: "changePasswordFailure")
                }
                Text(ChangePasswordCopy.otherDevices)
                    .font(.system(size: 11))
                    .foregroundStyle(PalTokens.textTertiary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("changePasswordFootnote")
            }
            .padding(.horizontal, 15)
            .padding(.vertical, 16)
            .onSubmit(submit)
            PalHairline(color: PalTokens.panelBorder)
            footer
        }
        .onDisappear { model.discard() }
        .palEscapePolicy(EscapePolicy(blocking: .inFlight, when: model.isSubmitting))
    }

    @ViewBuilder
    private var newPasswordHint: some View {
        if let problem = model.form.newPasswordIssue {
            issue(ChangePasswordCopy.message(for: problem), identifier: "changePasswordNewIssue")
        } else if let problem = model.form.confirmationIssue {
            issue(ChangePasswordCopy.message(for: problem), identifier: "changePasswordConfirmIssue")
        } else {
            hint(ChangePasswordCopy.tooShort, identifier: "changePasswordPolicy")
                .foregroundStyle(PalTokens.textTertiary)
        }
    }

    private var footer: some View {
        HStack(spacing: 7) {
            Spacer()
            Button("Cancel", action: close)
                .glassButtonStyle()
                .palCancelShortcut()
                .disabled(model.isSubmitting)
                .accessibilityIdentifier("changePasswordCancel")
            PrimaryCapsuleButton(
                title: model.isSubmitting ? ChangePasswordCopy.changing : ChangePasswordCopy.title,
                isBusy: model.isSubmitting, fillsWidth: false, action: submit
            )
            .disabled(!model.canSubmit)
            .accessibilityIdentifier("changePasswordSubmit")
        }
        .padding(.trailing, 11)
        .frame(height: 52)
    }

    private func field(_ title: String, text: Binding<String>, identifier: String) -> some View {
        PalGlassTextField(title, text: text, isSecure: true, identifier: identifier, minHeight: 34, fontSize: 13)
            .textContentType(.password)
            .privacySensitive()
            .disabled(model.isSubmitting)
    }

    private func issue(_ text: String, identifier: String) -> some View {
        hint(text, identifier: identifier)
            .foregroundStyle(Color(theme.palette.destructive))
    }

    private func hint(_ text: String, identifier: String) -> some View {
        Text(text)
            .font(.system(size: 11))
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .accessibilityIdentifier(identifier)
    }

    private func submit() {
        guard model.canSubmit else { return }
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
