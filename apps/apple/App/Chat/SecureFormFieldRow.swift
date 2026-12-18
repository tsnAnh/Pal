import PalChat
import PalDesign
import PalProtocol
import SwiftUI

struct SecureFormFieldRow: View {
    let form: SecureFormModel
    let field: SecureFormField

    @Environment(\.hermesTheme) private var theme

    private var text: Binding<String> {
        Binding(get: { form.text(for: field.id) }, set: { form.setText($0, for: field.id) })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(verbatim: field.label)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                if field.optional {
                    Text("Optional")
                        .font(.caption)
                        .foregroundStyle(Color(theme.palette.textTertiary))
                }
            }
            HStack(spacing: 8) {
                input
                if field.secret { revealButton }
            }
            .padding(.horizontal, 12)
            .frame(minHeight: ChatMetrics.minimumHitTarget)
            .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .disabled(form.isLocked)
            if let help = field.help {
                Text(verbatim: help)
                    .font(.footnote)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder
    private var input: some View {
        if field.secret {
            SecretField(
                field.label,
                prompt: field.placeholder,
                text: text,
                identifier: "secureFormField-\(field.id)",
                isRevealed: form.isRevealed(field.id)
            )
        } else {
            PalTextField(field.label, text: text, prompt: field.placeholder.map { Text(verbatim: $0) })
                .autocorrectionDisabled()
                .neverAutocapitalized()
                .privacySensitive()
                .accessibilityIdentifier("secureFormField-\(field.id)")
        }
    }

    private var revealButton: some View {
        let revealed = form.isRevealed(field.id)
        return Button { form.toggleReveal(field.id) } label: {
            PalIcon(revealed ? "eye.slash" : "eye", ink: .secondary)
                .frame(minWidth: 32, minHeight: ChatMetrics.minimumHitTarget)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(verbatim: revealed ? String(localized: "Hide \(field.label)") : String(localized: "Show \(field.label)")))
        .accessibilityIdentifier("secureFormReveal-\(field.id)")
    }
}
