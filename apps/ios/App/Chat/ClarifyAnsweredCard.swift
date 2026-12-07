import PalChat
import PalDesign
import SwiftUI

struct ClarifyAnsweredCard: View {
    let settled: ClarifySettled
    var accent: BotAccent?

    @Environment(\.hermesTheme) private var theme

    private var recap: String? {
        let skipped = settled.entries.filter(\.isSkipped).count
        guard skipped > 0 else { return nil }
        let answered = settled.entries.count - skipped
        return String(localized: "\(answered) answered · \(skipped) skipped")
    }

    private var keepsConfirm: Bool { settled.isSingle && settled.entries[0].multiSelect && !settled.entries[0].choices.isEmpty }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(settled.entries.enumerated()), id: \.offset) { index, entry in
                ClarifyAnsweredQuestion(entry: entry, stacked: !settled.isSingle, accent: accent)
                    .padding(.top, index == 0 ? 0 : 12)
            }
            if let recap {
                Text(recap)
                    .font(.footnote)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .padding(.top, 8)
                    .accessibilityIdentifier("clarifyRecap")
            }
            if keepsConfirm {
                Button("Confirm and continue") {}
                    .glassButtonStyle()
                    .chatRowFrame(for: .system)
                    .padding(.top, 8)
                    .accessibilityIdentifier("clarifyAnsweredConfirm")
            }
        }
        .allowsHitTesting(false)
        .disabled(true)
        .clarifySurface()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(settled.isSingle ? "clarifyAnswered" : "clarifyAnsweredForm")
    }
}

private struct ClarifyAnsweredQuestion: View {
    let entry: ClarifySettled.Entry
    let stacked: Bool
    var accent: BotAccent?

    @FocusState private var focus: Bool

    var body: some View {
        let picked = entry.selectedIndices
        let typed = entry.typedText
        VStack(alignment: .leading, spacing: 4) {
            ClarifyHeadline(text: entry.question)
            ForEach(Array(entry.choices.enumerated()), id: \.offset) { index, choice in
                let isPicked = picked.contains(index)
                let showsCheck = stacked && isPicked && entry.multiSelect
                Button {} label: {
                    ClarifyRow(
                        letter: showsCheck ? nil : ClarifyRow.letter(index),
                        text: choice,
                        style: isPicked ? .chosen : .choice,
                        accent: accent
                    )
                }
                .buttonStyle(LockedRowButtonStyle())
                .accessibilityLabel(Text(verbatim: "\(ClarifyRow.letter(index)), \(choice)"))
                .accessibilityAddTraits(isPicked ? .isSelected : [])
                .accessibilityIdentifier("clarifyAnsweredChoice-\(index)")
            }
            if !entry.choices.isEmpty || !stacked {
                ClarifyInputRow(
                    letter: ClarifyRow.letter(entry.choices.count), text: .constant(typed), focused: $focus,
                    hasText: !typed.isEmpty, accent: accent, identifierPrefix: "clarifyAnswered"
                ) {}
            } else {
                ClarifyOpenField(text: .constant(typed), focused: $focus, identifierPrefix: "clarifyAnswered") {}
            }
        }
    }
}

private struct LockedRowButtonStyle: ButtonStyle { // glass-lint: ok
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.environment(\.isEnabled, true)
    }
}
