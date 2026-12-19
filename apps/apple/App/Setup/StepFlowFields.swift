import PalAuth
import PalConnect
import PalDesign
import SwiftUI

struct StepCopyCard: View {
    let label: String
    let value: String
    let identifier: String

    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: StepFieldMetrics.labelGap) {
            Text(label)
                .hermesText(.rowSubtitle)
                .fontWeight(.semibold)
                .foregroundStyle(PalTokens.textSecondary)
            HStack(spacing: 10) {
                Text(value)
                    .font(.ramp(iOS: .footnote, mac: .body, design: .monospaced))
                    .foregroundStyle(PalTokens.textPrimary)
                    .textSelection(.enabled)
                    .lineLimit(8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("\(identifier)Value")
                copyButton
            }
            .padding(.leading, StepFieldMetrics.horizontalPadding)
            .padding(.trailing, 6)
            .padding(.vertical, 6)
            .frame(minHeight: StepFieldMetrics.minHeight)
            .background(PalTokens.control, in: RoundedRectangle(cornerRadius: StepFieldMetrics.radius, style: .continuous))
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }

    private var copyButton: some View {
        Button {
            Pasteboard.string = value
            copied = true
        } label: {
            #if os(macOS)
            Label(copied ? String(localized: "Copied") : String(localized: "Copy"), palIcon: copied ? "checkmark" : "doc.on.doc")
            #else
            PalIcon(copied ? "checkmark" : "doc.on.doc")
                .frame(minWidth: 28, minHeight: 28)
            #endif
        }
        .glassButtonStyle()
        .buttonBorderShape(.capsule)
        .accessibilityLabel(Text(copied ? String(localized: "Copied") : String(localized: "Copy")))
        .accessibilityIdentifier("\(identifier)Button")
    }
}

enum StepFieldMetrics {
    static let labelGap: CGFloat = 6
    #if os(macOS)
    static let minHeight: CGFloat = 32
    static let radius: CGFloat = 8
    static let horizontalPadding: CGFloat = 10
    static let verticalPadding: CGFloat = 6
    #else
    static let minHeight: CGFloat = 48
    static let radius: CGFloat = PalMetrics.cardRadius
    static let horizontalPadding: CGFloat = 16
    static let verticalPadding: CGFloat = 12
    #endif
}

struct StepPasteFields: View {
    let model: StepFlowModel
    let fields: [SetupField]
    var refusal: SetupStatus?

    @State private var clipboardMark: Int?
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.screenMargin) {
            ForEach(fields) { field in entry(field) }
            if let refusal {
                Text(verbatim: "\(refusal.title). \(refusal.reason)")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.destructive))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("stepFlowRefusal")
            }
            Text(savedNote)
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textTertiary)
                .accessibilityIdentifier("stepFlowFieldsNote")
        }
        .onDisappear { scrubClipboard() }
    }

    private var savedNote: String {
        if !fields.contains(where: \.secret) { return String(localized: "Saved on your Pal.") }
        return fields.count == 1
            ? String(localized: "Saved on your Pal. It can't be read back.")
            : String(localized: "Saved on your Pal for every device. They can't be read back.")
    }

    private func binding(_ field: SetupField) -> Binding<String> {
        Binding(get: { model.engine.value(for: field.id) }, set: { model.setValue($0, for: field.id) })
    }

    private func entry(_ field: SetupField) -> some View {
        let shape = model.engine.shape(of: field.id)
        return VStack(alignment: .leading, spacing: StepFieldMetrics.labelGap) {
            Text(field.label)
                .hermesText(.rowSubtitle)
                .fontWeight(.semibold)
                .foregroundStyle(PalTokens.textSecondary)
            input(field)
                .padding(.horizontal, StepFieldMetrics.horizontalPadding)
                .padding(.vertical, StepFieldMetrics.verticalPadding)
                .frame(minHeight: StepFieldMetrics.minHeight)
                .background(PalTokens.control, in: RoundedRectangle(cornerRadius: StepFieldMetrics.radius, style: .continuous))
                .overlay {
                    RoundedRectangle(cornerRadius: StepFieldMetrics.radius, style: .continuous)
                        .strokeBorder(refusal == nil ? border(shape) : Color(theme.palette.destructive), lineWidth: 1.5)
                }
            if refusal == nil, let message = shape.message(label: field.label) {
                Text(message)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(shape.isValid ? PalTokens.textSecondary : Color(theme.palette.destructive))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("stepFlowHint-\(field.id)")
            }
        }
    }

    private func border(_ shape: SetupFieldShape) -> Color {
        switch shape {
        case .empty: Color.clear
        case .valid: PalTokens.borderStrong
        default: Color(theme.palette.destructive)
        }
    }

    @ViewBuilder
    private func input(_ field: SetupField) -> some View {
        if field.secret {
            SecretField(field.label, text: binding(field), identifier: "stepFlowField-\(field.id)")
                .onChange(of: model.engine.value(for: field.id)) { old, new in
                    if old.isEmpty, new.count > 8 { clipboardMark = PasteboardScrub(SystemPasteboard()).mark() }
                }
        } else {
            PalTextField(field.label, text: binding(field))
                .font(.ramp(iOS: .footnote, mac: .body, design: .monospaced))
                .autocorrectionDisabled()
                #if os(iOS)
                .textInputAutocapitalization(.never)
                #endif
                .accessibilityIdentifier("stepFlowField-\(field.id)")
        }
    }

    private func scrubClipboard() {
        guard let mark = clipboardMark else { return }
        PasteboardScrub(SystemPasteboard()).clear(ifUnchangedSince: mark)
        clipboardMark = nil
    }
}
