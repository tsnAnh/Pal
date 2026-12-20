#if os(iOS)
import PalChat
import PalDesign
import SwiftUI

@MainActor
struct MessageSheet: View {
    let actions: MessageActions
    let page: MessageSheetPage
    let dismiss: () -> Void

    @State private var contentHeight = Self.estimatedHeight

    private static let estimatedHeight: CGFloat = 420
    private static let selectTextMaxHeight: CGFloat = 360

    var body: some View {
        ScrollView {
            VStack(spacing: 8) {
                Text(title)
                    .font(.headline)
                    .foregroundStyle(PalTokens.textPrimary)
                    .frame(minHeight: MessageMenuMetrics.rowHeight)
                pageContent
            }
            .padding(.horizontal, 16)
            .padding(.top, 24)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { contentHeight = $0 }
        }
        .scrollBounceBehavior(.basedOnSize)
        .presentationDetents([.height(contentHeight)])
        .presentationDragIndicator(.visible)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("messageSheet")
        .accessibilityAction(.escape) { dismiss() }
    }

    private var title: String {
        switch page {
        case .reactions: String(localized: "React")
        case .selectText: MessageAction.selectText.title(speakingRowID: nil, rowID: actions.rowID)
        }
    }

    @ViewBuilder
    private var pageContent: some View {
        switch page {
        case .reactions:
            EmojiPickerView(selected: actions.reaction, ink: actions.ink, columns: 7) { emoji in
                dismiss()
                actions.react(emoji)
            }
        case .selectText:
            SelectableTextView(text: actions.text, maxHeight: Self.selectTextMaxHeight)
                .frame(maxWidth: .infinity)
                .background(PalTokens.chipFill, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        }
    }
}
#endif
