import PalDesign
import SwiftUI

extension ConnectionView {
    @ViewBuilder
    var form: some View {
        #if os(macOS)
        macForm
        #else
        phoneForm
        #endif
    }

    #if os(macOS)
    private var macForm: some View {
        VStack(alignment: .leading, spacing: 0) {
            labeledField(String(localized: "Pal address"), isInvalid: issue?.addressMessage != nil, field: .address) {
                addressInput
            } trailing: {
                discoveryStatus
            }
            if let message = issue?.addressMessage { issueText(message) }
            if model.account != nil {
                labeledField(String(localized: "Username"), field: .username) { usernameInput }
                    .padding(.top, SignInMetrics.fieldSpacing)
                labeledField(String(localized: "Password"), field: .password) { passwordInput }
                    .padding(.top, SignInMetrics.fieldSpacing)
            }
            if let message = issue?.credentialsMessage { issueText(message) }
        }
        .opacity(model.isBusy ? SignInMetrics.busyOpacity : 1)
        .disabled(model.isBusy)
    }

    private func labeledField<Field: View, Trailing: View>(
        _ label: String,
        isInvalid: Bool = false,
        field: SignInField,
        @ViewBuilder input: () -> Field,
        @ViewBuilder trailing: () -> Trailing = { EmptyView() }
    ) -> some View {
        let shape = RoundedRectangle(cornerRadius: SignInMetrics.fieldRadius, style: .continuous)
        let focused = focus == field
        return VStack(alignment: .leading, spacing: SignInMetrics.labelToField) {
            Text(label)
                .font(.subheadline)
                .foregroundStyle(PalTokens.textSecondary)
                .padding(.leading, 2)
                .accessibilityHidden(true)
            HStack(spacing: 8) {
                input()
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                    .accessibilityLabel(Text(label))
                trailing()
            }
            .padding(.horizontal, 8)
            .frame(minHeight: SignInMetrics.fieldHeight)
            .background(PalTokens.control, in: shape)
            .overlay {
                if isInvalid {
                    shape.strokeBorder(Color(theme.palette.destructive), lineWidth: 1)
                } else if focused {
                    shape.strokeBorder(PalTokens.borderStrong, lineWidth: 2)
                }
            }
            .contentShape(shape)
            .onTapGesture { focus = field }
        }
    }
    #else
    private var phoneForm: some View {
        VStack(alignment: .leading, spacing: 0) {
            GroupedCard(accessibilityIdentifier: "signInFields") {
                row(String(localized: "Address")) { addressInput } trailing: { discoveryStatus }
                if model.account != nil {
                    row(String(localized: "Username")) { usernameInput }
                    row(String(localized: "Password")) { passwordInput }
                }
            }
            .environment(\.groupedCardStyle, .insetGrouped)
            .environment(\.groupedCardDividers, true)
            .padding(.horizontal, -GroupedCardStyle.insetGrouped.margin)
            .opacity(model.isBusy ? SignInMetrics.busyOpacity : 1)
            .disabled(model.isBusy)
            if let message = issue?.addressMessage ?? issue?.credentialsMessage {
                issueText(message)
                    .padding(.horizontal, PalMetrics.rowInset)
            }
        }
    }

    private func row<Field: View, Trailing: View>(
        _ label: String,
        @ViewBuilder input: () -> Field,
        @ViewBuilder trailing: () -> Trailing = { EmptyView() }
    ) -> some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(spacing: SignInMetrics.rowSpacing))
        return HStack(spacing: SignInMetrics.rowSpacing) {
            layout {
                Text(label)
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                    .frame(minWidth: typeSize.isAccessibilitySize ? nil : SignInMetrics.labelWidth, alignment: .leading)
                    .fixedSize(horizontal: !typeSize.isAccessibilitySize, vertical: true)
                    .accessibilityHidden(true)
                input()
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                    .accessibilityLabel(Text(label))
            }
            trailing()
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, typeSize.isAccessibilitySize ? 12 : 0)
        .frame(minHeight: GroupedCardStyle.insetGrouped.rowMinimumHeight)
    }
    #endif
}
