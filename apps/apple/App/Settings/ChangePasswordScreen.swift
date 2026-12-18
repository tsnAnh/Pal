import PalDesign
import SwiftUI

struct ChangePasswordScreen: View {
    private enum Field: Hashable {
        case current
        case new
        case confirmation
    }

    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: ChangePasswordModel
    @FocusState private var focus: Field?
    @Environment(\.hermesTheme) private var theme

    init(hub: SettingsHub, connection: ConnectionModel, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { ChangePasswordModel { current, new in try await connection.changePassword(current: current, to: new) } }
    }

    var body: some View {
        @Bindable var model = model
        SettingsPage(title: ChangePasswordCopy.title, identifier: "changePasswordScreen", back: back) {
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                GroupedCard(accessibilityIdentifier: "changePasswordCurrentCard") {
                    passwordField(
                        ChangePasswordCopy.currentField, text: $model.form.current, field: .current,
                        content: .password, identifier: "changePasswordCurrentField"
                    )
                }
                if model.currentRejected {
                    issueLine(ChangePasswordCopy.wrongCurrent, identifier: "changePasswordCurrentIssue")
                }
            }
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                GroupedCard(accessibilityIdentifier: "changePasswordNewCard") {
                    passwordField(
                        ChangePasswordCopy.newField, text: $model.form.new, field: .new,
                        content: .choosingPassword, identifier: "changePasswordNewField"
                    )
                    passwordField(
                        ChangePasswordCopy.confirmField, text: $model.form.confirmation, field: .confirmation,
                        content: .choosingPassword, identifier: "changePasswordConfirmField"
                    )
                }
                if let issue = model.form.newPasswordIssue {
                    issueLine(ChangePasswordCopy.message(for: issue), identifier: "changePasswordNewIssue")
                } else if let issue = model.form.confirmationIssue {
                    issueLine(ChangePasswordCopy.message(for: issue), identifier: "changePasswordConfirmIssue")
                } else {
                    CardFootnote(ChangePasswordCopy.tooShort, accessibilityIdentifier: "changePasswordPolicy")
                }
            }
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                PrimaryCapsuleButton(
                    title: model.isSubmitting ? ChangePasswordCopy.changing : ChangePasswordCopy.title,
                    isBusy: model.isSubmitting, action: submit
                )
                .disabled(!model.canSubmit)
                .accessibilityIdentifier("changePasswordSubmit")
                .padding(.horizontal, PalMetrics.screenMargin)
                if let failure = model.failure {
                    issueLine(failure, identifier: "changePasswordFailure")
                }
            }
            CardFootnote(ChangePasswordCopy.otherDevices, accessibilityIdentifier: "changePasswordFootnote")
        }
        .onDisappear { model.discard() }
    }

    private func passwordField(
        _ title: String, text: Binding<String>, field: Field, content: PlatformTextContentType, identifier: String
    ) -> some View {
        PalTextField(title, text: text, isSecure: true)
            .textContentType(content)
            .neverAutocapitalized()
            .autocorrectionDisabled()
            .focused($focus, equals: field)
            .disabled(model.isSubmitting)
            .submitLabel(field == .confirmation ? .done : .next)
            .onSubmit { advance(from: field) }
            .hermesText(.rowTitle)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .accessibilityLabel(Text(title))
            .accessibilityIdentifier(identifier)
    }

    private func issueLine(_ text: String, identifier: String) -> some View {
        Text(text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(Color(theme.palette.destructive))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset - 3)
            .accessibilityIdentifier(identifier)
    }

    private func advance(from field: Field) {
        switch field {
        case .current: focus = .new
        case .new: focus = .confirmation
        case .confirmation: submit()
        }
    }

    private func submit() {
        guard model.canSubmit else { return }
        focus = nil
        let hub = hub
        let back = back
        Task {
            guard await model.submit() else { return }
            back()
            hub.message = ChangePasswordCopy.changed
        }
    }
}

private extension PlatformTextContentType {
    static var choosingPassword: PlatformTextContentType {
        #if os(iOS)
        .newPassword
        #else
        .password
        #endif
    }
}
