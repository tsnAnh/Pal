import PalDesign
import PalRoster
import SwiftUI

enum BotFormStyle {
    case sheet
    case panel

    var fieldRadius: CGFloat { 12 }
    var fieldMinHeight: CGFloat { self == .sheet ? 48 : 38 }
    var fieldFill: Color { self == .sheet ? PalTokens.elevated : PalTokens.chipFill }
    var captionFont: Font { self == .sheet ? .footnote : .caption }
}

extension BotNameState {
    var message: LocalizedStringKey? {
        switch self {
        case .taken: "A bot with that name already exists."
        case .invalid: "That name can’t be used. Use letters or numbers, and a name that isn’t reserved."
        case .tooLong: "Choose a name between 1 and \(BotAdmin.maximumTitleLength) characters."
        case .empty, .unchanged, .valid: nil
        }
    }
}

extension CreateBotModel.Failure {
    var message: LocalizedStringKey? {
        switch self {
        case .permissionDenied: "This device isn't allowed to create bots."
        case .unavailable: "Couldn't create the bot. Try again."
        case .nameTaken, .invalidName: nil
        }
    }
}

struct BotNameField: View {
    @Binding var text: String
    @Binding var isFocused: Bool
    let state: BotNameState
    var failure: LocalizedStringKey?
    let style: BotFormStyle
    var alignment: TextAlignment = .center
    var prompt: LocalizedStringKey = "Name your bot"
    var fieldIdentifier = "botNameField"
    var errorIdentifier = "createBotError"
    var handle: LocalizedStringKey?
    var createLook: BotLookMetrics?
    var onSubmit: () -> Void = {}

    @FocusState private var focused: Bool
    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: style.fieldRadius, style: .continuous) }
    private var message: LocalizedStringKey? { state.message ?? failure }
    private var rings: Bool { (style == .panel || createLook != nil) && focused && !state.isRefusal }

    var body: some View {
        VStack(alignment: .leading, spacing: createLook == nil ? 8 : 7) {
            field
            if let message {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    PalIcon("exclamationmark.triangle", ink: .destructive)
                        .accessibilityHidden(true)
                    Text(message)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .font(style.captionFont)
                .foregroundStyle(Color(theme.palette.destructive))
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier(errorIdentifier)
            } else if let handle {
                Text(handle)
                    .font(style.captionFont)
                    .foregroundStyle(PalTokens.textTertiary)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 3)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("createBotHandle")
            }
        }
        .onChange(of: focused) { _, now in if isFocused != now { isFocused = now } }
        .onChange(of: isFocused, initial: true) { _, now in if focused != now { focused = now } }
    }

    private var field: some View {
        let wraps = typeSize.isAccessibilitySize
        return PalTextField("", text: $text, prompt: Text(prompt), axis: wraps ? .vertical : nil)
            .font(style == .sheet || createLook != nil ? PalTextStyle.nameField.font : .body)
            .foregroundStyle(PalTokens.textPrimary)
            .lineLimit(1...(wraps ? 4 : 1))
            .multilineTextAlignment(alignment)
            .focused($focused)
            .submitLabel(.done)
            .onSubmit(onSubmit)
            .onChange(of: text) { _, now in
                guard now.contains(where: \.isNewline) else { return }
                text = String(now.filter { !$0.isNewline })
                onSubmit()
            }
            .padding(.horizontal, 14)
            .frame(minHeight: createLook?.fieldHeight ?? style.fieldMinHeight)
            .background(style.fieldFill, in: shape)
            .background {
                if rings { shape.inset(by: -3).stroke(PalTokens.link.opacity(0.3), lineWidth: 3) }
            }
            .overlay { shape.strokeBorder(border, lineWidth: state.isRefusal ? 1 : (rings ? 1.5 : 1)) }
            .contentShape(shape)
            .onTapGesture { focused = true }
            .accessibilityLabel(Text("Bot name"))
            .accessibilityIdentifier(fieldIdentifier)
    }

    private var border: Color {
        if state.isRefusal { return Color(theme.palette.destructive) }
        return rings ? PalTokens.link : PalTokens.fieldBorder
    }
}
