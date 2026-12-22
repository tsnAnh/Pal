import Foundation
import PalChat

extension ChatModel {
    var slashItems: [SlashItem] { links.slashSkills.items(for: openedBot.name) }

    func mentionableBots() -> [MentionBot] {
        roster.bots.filter { !$0.isHidden && $0.name != openedBot.name }.map(MentionBot.init)
    }
}
