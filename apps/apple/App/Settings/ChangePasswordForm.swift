import PalDesign
import SwiftUI

enum ChangePasswordField: Hashable {
    case current
    case new
    case confirmation
}

struct ChangePasswordForm: View {
    @Bindable var model: ChangePasswordModel
    var focus: FocusState<ChangePasswordField?>.Binding
    let submit: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: formSpacing) {
            hero
            VStack(alignment: .leading, spacing: lineGap) {
                PasswordFieldGroup(identifier: "changePasswordCurrentCard") {
                    field(
                        ChangePasswordCopy.currentField, text: $model.form.current, field: .current,
                        content: .password, identifier: "changePasswordCurrentField"
                    )
                }
                if model.currentRejected {
                    issueLine(ChangePasswordCopy.wrongCurrent, identifier: "changePasswordCurrentIssue")
                }
            }
            VStack(alignment: .leading, spacing: lineGap) {
                PasswordFieldGroup(identifier: "changePasswordNewCard") {
                    field(
                        ChangePasswordCopy.newField, text: $model.form.new, field: .new,
                        content: .choosingPassword, identifier: "changePasswordNewField"
                    )
                    field(
                        ChangePasswordCopy.confirmField, text: $model.form.confirmation, field: .confirmation,
                        content: .choosingPassword, identifier: "changePasswordConfirmField"
                    )
                }
                newPasswordLine
            }
            if let failure = model.failure {
                issueLine(failure, identifier: "changePasswordFailure")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        #if os(macOS)
        .onSubmit(submit)
        #endif
    }

    private var formSpacing: CGFloat {
        #if os(macOS)
        14
        #else
        PalMetrics.captionToCardGap + 6
        #endif
    }

    private var lineGap: CGFloat {
        #if os(macOS)
        8
        #else
        PalMetrics.captionToCardGap
        #endif
    }

    @ViewBuilder
    private var hero: some View {
        #if os(macOS)
        HStack(alignment: .top, spacing: 12) {
            PalIconTile("lock", size: 56, tone: .neutral)
            Text(ChangePasswordCopy.otherDevices)
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 2)
                .accessibilityIdentifier("changePasswordFootnote")
        }
        #else
        VStack(spacing: 8) {
            PalIconTile("lock", size: 56, tone: .neutral)
            Text(ChangePasswordCopy.otherDevices)
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, PalMetrics.screenMargin)
                .accessibilityIdentifier("changePasswordFootnote")
        }
        .frame(maxWidth: .infinity)
        #endif
    }

    @ViewBuilder
    private var newPasswordLine: some View {
        if let issue = model.form.newPasswordIssue {
            issueLine(ChangePasswordCopy.message(for: issue), identifier: "changePasswordNewIssue")
        } else if let issue = model.form.confirmationIssue {
            issueLine(ChangePasswordCopy.message(for: issue), identifier: "changePasswordConfirmIssue")
        } else {
            Text(ChangePasswordCopy.tooShort)
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textTertiary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, linePadding)
                .accessibilityIdentifier("changePasswordPolicy")
        }
    }

    private var linePadding: CGFloat {
        #if os(macOS)
        4
        #else
        PalMetrics.screenMargin + PalMetrics.rowInset - 3
        #endif
    }

    @ViewBuilder
    private func field(
        _ title: String, text: Binding<String>, field: ChangePasswordField, content: PlatformTextContentType, identifier: String
    ) -> some View {
        #if os(macOS)
        PalGlassTextField(title, text: text, isSecure: true, identifier: identifier, minHeight: 34)
            .textContentType(content)
            .privacySensitive()
            .disabled(model.isSubmitting)
        #else
        PalTextField(title, text: text, isSecure: true)
            .textContentType(content)
            .neverAutocapitalized()
            .autocorrectionDisabled()
            .focused(focus, equals: field)
            .disabled(model.isSubmitting)
            .submitLabel(field == .confirmation ? .done : .next)
            .onSubmit { advance(from: field) }
            .hermesText(.rowTitle)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .privacySensitive()
            .accessibilityLabel(Text(title))
            .accessibilityIdentifier(identifier)
        #endif
    }

    private func issueLine(_ text: String, identifier: String) -> some View {
        Text(text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(Color(theme.palette.destructive))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, linePadding)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(identifier)
    }

    #if os(iOS)
    private func advance(from field: ChangePasswordField) {
        switch field {
        case .current: focus.wrappedValue = .new
        case .new: focus.wrappedValue = .confirmation
        case .confirmation: submit()
        }
    }
    #endif
}

private struct PasswordFieldGroup<Content: View>: View {
    let identifier: String
    @ViewBuilder let content: Content

    var body: some View {
        #if os(macOS)
        VStack(alignment: .leading, spacing: 8) { content }
        #else
        GroupedCard(accessibilityIdentifier: identifier) { content }
        #endif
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
