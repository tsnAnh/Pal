import PalDesign

struct ChatRunSpeaker: Equatable {
    let name: String
    let avatar: BotAvatarSpec
}

struct ChatRowContext: Equatable {
    let accent: BotAccent?
    let speaker: ChatRunSpeaker?
    let findQuery: String
    let isCurrentMatch: Bool
    let reaction: String?
    let answeringConnections: Set<String>
}

extension ChatModel {
    var isOffline: Bool { connection != .live }
    var chatAccent: BotAccent? { bot.usesPrimaryLook ? nil : bot.accent }

    var rowContextSource: ChatRowContextSource {
        let finding = isFinding
        return ChatRowContextSource(
            accent: chatAccent,
            speaker: ChatRunSpeaker(name: bot.displayName, avatar: bot.spec),
            findQuery: finding ? findQuery : "",
            findMatchIDs: finding ? findMatchIDs : [],
            currentFindRowID: currentFindRowID,
            reactions: reactions,
            answeringConnections: answeringConnections
        )
    }
}

struct ChatRowContextSource {
    let accent: BotAccent?
    let speaker: ChatRunSpeaker
    let findQuery: String
    let findMatchIDs: Set<String>
    let currentFindRowID: String?
    let reactions: [String: String]
    let answeringConnections: Set<String>

    func context(for row: ChatRow) -> ChatRowContext {
        var answering: Set<String> = []
        if case .connection = row.kind { answering = answeringConnections }
        var heads = false
        if case .head = row.run.role { heads = true }
        return ChatRowContext(
            accent: accent,
            speaker: heads ? speaker : nil,
            findQuery: findMatchIDs.contains(row.id) ? findQuery : "",
            isCurrentMatch: currentFindRowID == row.id,
            reaction: reactions[row.id] ?? row.agentReaction,
            answeringConnections: answering
        )
    }
}
