import Foundation
import PalProtocol

public struct BotExchange: Sendable, Hashable {
    public var sender: BotSender
    public var kind: BotThreadLink.Kind
    public var count: Int

    public init(sender: BotSender, kind: BotThreadLink.Kind, count: Int) {
        self.sender = sender
        self.kind = kind
        self.count = count
    }
}

private enum BotTurnPart {
    case ownerFacing
    case request(BotSender)
    case ownerQuestion
    case draft(request: Int)
    case reply(request: Int)

    var requestIndex: Int? {
        switch self {
        case .draft(let request), .reply(let request): request
        case .ownerFacing, .request, .ownerQuestion: nil
        }
    }

    static func parts(of rows: [ChatTimelineRow]) -> [BotTurnPart] {
        var parts = [BotTurnPart](repeating: .ownerFacing, count: rows.count)
        var request: Int?
        var lastText: Int?
        for (index, row) in rows.enumerated() {
            if row.startsTurn {
                (request, lastText) = (nil, nil)
                if case .botMessage(let sender, _) = row.item.inbound {
                    parts[index] = .request(sender)
                    request = index
                }
                continue
            }
            guard let request, row.isFinishedText else { continue }
            if index + 1 < rows.count, row.asksOwner(through: rows[index + 1]) {
                parts[index] = .ownerQuestion
                continue
            }
            if let lastText { parts[lastText] = .draft(request: request) }
            parts[index] = .reply(request: request)
            lastText = index
        }
        return parts
    }
}

private extension ChatTimelineRow {
    var startsTurn: Bool {
        switch item.content {
        case .user: true
        case .clarifyAnswered: entryID != nil && item.id.hasPrefix(Timeline.queuedAnswerPrefix)
        default: false
        }
    }

    var isFinishedText: Bool {
        guard case .assistant(let text, _, false) = item.content else { return false }
        return !text.isEmpty && !TranscriptVisibility.isHidden(item)
    }

    func asksOwner(through next: ChatTimelineRow) -> Bool {
        guard entryID == next.entryID else { return false }
        switch next.item.content {
        case .clarify, .clarifyAnswered, .secureForm, .connection: return true
        case .user, .assistant, .tool, .botThread, .botExchange, .noProvider: return false
        }
    }
}

struct BotExchangeFold {
    private enum Owner {
        case link(BotThreadLink)
        case unlinked(BotSender, request: Int)

        var key: String {
            switch self {
            case .link(let link): "link:\(link.anchorUID)"
            case .unlinked(_, let request): "request:\(request)"
            }
        }

        var defaultKind: BotThreadLink.Kind {
            switch self {
            case .link(let link): link.kind
            case .unlinked: .messageFrom
            }
        }
    }

    private struct Group {
        var owner: Owner
        var row: ChatTimelineRow
        var kind: BotThreadLink.Kind
        var messages: Int
        var isFirst: Bool
    }

    private enum Slot {
        case row(ChatTimelineRow)
        case group(Int)
    }

    private var groups: [Group] = []
    private var slots: [Slot] = []
    private var open: [String: (group: Int, breaks: Int)] = [:]
    private var breaks = 0

    static func fold(
        _ rows: [ChatTimelineRow], links: [BotThreadLink], isShown: (ChatTimelineRow) -> Bool
    ) -> [ChatTimelineRow] {
        var linkOf: [String: BotThreadLink] = [:]
        for link in links {
            for uid in [link.anchorUID] + link.coveredUIDs where linkOf[uid] == nil { linkOf[uid] = link }
        }
        var fold = BotExchangeFold()
        for (index, part) in BotTurnPart.parts(of: rows).enumerated() {
            let row = rows[index]
            if let owner = owner(of: part, at: index, in: rows, linkOf: linkOf) {
                fold.add(row, part, owner)
            } else {
                fold.slots.append(.row(row))
                if isShown(row) { fold.breaks += 1 }
            }
        }
        return fold.painted()
    }

    private static func owner(
        of part: BotTurnPart, at index: Int, in rows: [ChatTimelineRow], linkOf: [String: BotThreadLink]
    ) -> Owner? {
        if case .ownerQuestion = part { return nil }
        if let link = rows[index].item.uid.flatMap({ linkOf[$0] }) { return .link(link) }
        if case .request(let sender) = part { return .unlinked(sender, request: index) }
        guard let request = part.requestIndex else { return nil }
        if let link = rows[request].item.uid.flatMap({ linkOf[$0] }) { return .link(link) }
        guard case .botMessage(let sender, _) = rows[request].item.inbound else { return nil }
        return .unlinked(sender, request: request)
    }

    private mutating func add(_ row: ChatTimelineRow, _ part: BotTurnPart, _ owner: Owner) {
        let kind: BotThreadLink.Kind? = switch part {
        case .request: .messageFrom
        case .reply: .messaged
        case .ownerFacing, .ownerQuestion, .draft: nil
        }
        if let current = open[owner.key], kind == nil || current.breaks == breaks {
            if kind != nil { groups[current.group].messages += 1 }
            return
        }
        let isFirst = open[owner.key] == nil
        open[owner.key] = (groups.count, breaks)
        slots.append(.group(groups.count))
        groups.append(Group(owner: owner, row: row, kind: kind ?? owner.defaultKind, messages: kind == nil ? 0 : 1, isFirst: isFirst))
    }

    private func painted() -> [ChatTimelineRow] {
        var later: [String: Int] = [:]
        for group in groups where !group.isFirst { later[group.owner.key, default: 0] += group.messages }
        return slots.map { slot in
            switch slot {
            case .row(let row): row
            case .group(let index): Self.paint(groups[index], laterMessages: later[groups[index].owner.key] ?? 0)
            }
        }
    }

    private static func paint(_ group: Group, laterMessages: Int) -> ChatTimelineRow {
        var row = group.row
        switch group.owner {
        case .link(var link):
            let anchorID = "bot-thread:\(link.anchorUID)"
            link.count = group.isFirst ? max(group.messages, link.count - laterMessages, 1) : group.messages
            link.kind = group.kind
            row.item = TranscriptItem(
                id: group.isFirst ? anchorID : "\(anchorID):\(row.item.uid ?? row.item.id)",
                content: .botThread(link),
                timestamp: row.item.timestamp,
                uid: group.isFirst ? link.anchorUID : row.item.uid
            )
        case .unlinked(let sender, _):
            if group.kind == .messageFrom, group.messages == 1 { return row }
            row.item = TranscriptItem(
                id: "bot-exchange:\(row.item.id)",
                content: .botExchange(BotExchange(sender: sender, kind: group.kind, count: group.messages)),
                timestamp: row.item.timestamp,
                uid: row.item.uid
            )
        }
        return row
    }
}
