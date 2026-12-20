#if os(iOS)
import PalChat
import PalDesign
import SwiftUI

@MainActor
struct MessageContextMenu: View {
    let actions: MessageActions
    let present: @MainActor (MessageSheetPage) -> Void

    private static let paletteReactions = Array(MessageReactions.choices.prefix(6))

    var body: some View {
        if actions.canReact() { reactionPalette }
        ForEach(Array(actions.plan(offersSelectText: true).groups.enumerated()), id: \.offset) { _, group in
            Section {
                ForEach(group, id: \.self) { item($0) }
            }
        }
    }

    private var reactionPalette: some View {
        ControlGroup {
            ForEach(Self.paletteReactions, id: \.self) { emoji in
                Toggle(isOn: reactionBinding(emoji)) { Text(emoji) }
                    .accessibilityLabel(Text(emoji))
                    .accessibilityIdentifier("contextReaction-\(emoji)")
            }
            Button { present(.reactions) } label: {
                Label("More Reactions", palIcon: "face.smiling")
            }
            .accessibilityIdentifier("contextMoreReactions")
        }
        .controlGroupStyle(.palette)
    }

    private func reactionBinding(_ emoji: String) -> Binding<Bool> {
        let actions = actions
        return Binding(get: { actions.reaction == emoji }, set: { _ in actions.react(emoji) })
    }

    @ViewBuilder
    private func item(_ action: MessageAction) -> some View {
        let title = action.title(speakingRowID: MessageSpeaker.shared.speakingRowID, rowID: actions.rowID)
        switch action {
        case .share:
            ShareLink(item: actions.text) { Label(title, palIcon: action.symbol) }
                .accessibilityIdentifier(action.identifier)
        case .selectText:
            button(title, symbol: action.symbol, identifier: action.identifier) { present(.selectText) }
        case .copyTable:
            Menu {
                button(String(localized: "Copy as Markdown"), symbol: "doc.on.doc", identifier: "contextCopyTableMarkdown") {
                    MessageActionRunner.copyTables(actions, as: .markdown)
                }
                button(String(localized: "Copy as TSV"), symbol: "tablecells", identifier: "contextCopyTableTSV") {
                    MessageActionRunner.copyTables(actions, as: .tsv)
                }
            } label: {
                Label(title, palIcon: action.symbol)
            }
            .accessibilityIdentifier(action.identifier)
        case .reply, .markUnread, .markRead, .copy, .speak, .retry:
            button(title, symbol: action.symbol, identifier: action.identifier) {
                MessageActionRunner.perform(action, on: actions)
            }
        }
    }

    private func button(_ title: String, symbol: String, identifier: String, perform: @escaping @MainActor () -> Void) -> some View {
        Button(action: perform) { Label(title, palIcon: symbol) }
            .accessibilityIdentifier(identifier)
    }
}
#endif
