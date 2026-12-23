import Foundation
@testable import PalChat
import PalProtocol
import Testing

@Suite("Bot-to-bot messages in the owner's chat")
struct BotExchangeFoldTests {
    private static let request = #"{"id": "ask", "role": "user", "text": "Message from 🤖 Beta (@beta): start?", "display_kind": "internal_notification"}"#
    private static let reply = #"{"id": "reply", "role": "assistant", "text": "Work order for beta"}"#

    private static func card(_ callID: String, text: String = "") -> String {
        let result = #"{\"responses\": [{\"question\": \"Now?\", \"status\": \"answered\", \"user_response\": \"Yes\"}]}"#
        return #"{"id": "card", "role": "assistant", "text": "\#(text)", "tools": [{"call_id": "\#(callID)", "name": "clarify", "result": "\#(result)"}]}"#
    }

    private func link(covering uids: [String], count: Int) -> BotThreadLink {
        BotThreadLink(
            anchorUID: "ask", threadID: "bt_x", exchangeID: "in:aa", kind: .messageFrom,
            counterpart: BotThreadParticipant(key: "local:beta", isSelf: false, localProfile: "beta", displayName: "Beta", handle: "beta"),
            coveredUIDs: uids, count: count
        )
    }

    private func painted(_ entries: [String], links: [BotThreadLink] = []) throws -> [String] {
        let page = #"{"entries": [\#(entries.joined(separator: ","))], "older": null, "revision": "r"}"#
        var timeline = Timeline()
        timeline.mergeNewest(try JSONDecoder().decode(TimelinePageWire.self, from: Data(page.utf8)))
        let rows = timeline.rows(links: links)
        #expect(Set(rows.map(\.item.id)).count == rows.count)
        return rows.map { row in
            switch row.item.content {
            case .user(let text, _):
                if case .botMessage(let sender, _) = row.item.inbound { "from \(sender.name)" } else { text }
            case .assistant(let text, _, _): text
            case .clarifyAnswered: "card"
            case .botThread(let link): "link \(Self.label(link.kind, link.count)) \(link.counterpart.displayName)"
            case .botExchange(let exchange): "\(Self.label(exchange.kind, exchange.count)) \(exchange.sender.name)"
            default: "other"
            }
        }
    }

    private static func label(_ kind: BotThreadLink.Kind, _ count: Int) -> String {
        count > 1 ? "\(count) with" : kind == .messaged ? "to" : "from"
    }

    @Test func aReplyToABotNeverShowsItsTextWhileTheLinksAreMissing() throws {
        #expect(try painted([Self.request, Self.card("toolu_1"), Self.reply]) == ["from Beta", "card", "to Beta"])
        #expect(try painted([Self.request, Self.reply]) == ["2 with Beta"])
    }

    @Test func aLinkFetchedBeforeTheReplyArrivedStillClaimsIt() throws {
        let stale = [link(covering: ["ask"], count: 1)]
        #expect(try painted([Self.request, Self.card("toolu_1"), Self.reply], links: stale) == ["link from Beta", "card", "link to Beta"])
        #expect(try painted([Self.request, Self.reply], links: stale) == ["link 2 with Beta"])
    }

    @Test func aCardSplitsTheCountOfItsExchange() throws {
        let entries = [Self.request, Self.card("toolu_1"), Self.reply]
        #expect(try painted(entries, links: [link(covering: ["ask", "reply"], count: 2)]) == ["link from Beta", "card", "link to Beta"])
        #expect(try painted(entries, links: [link(covering: ["ask", "reply"], count: 4)]) == ["link 3 with Beta", "card", "link to Beta"])
    }

    @Test func aQuestionForTheOwnerKeepsItsText() throws {
        let links = [link(covering: ["ask", "card", "reply"], count: 2)]
        let entries = [Self.request, Self.card("toolu_1", text: "Beta wants to start."), Self.reply]
        #expect(try painted(entries, links: links) == ["link from Beta", "Beta wants to start.", "card", "link to Beta"])
    }

    @Test func repliesToTheOwnerStayVisibleAfterABotTurn() throws {
        let toOwner = #"{"id": "own", "role": "assistant", "text": "Done, as you chose."}"#
        let typed = #"{"id": "typed", "role": "user", "text": "status?"}"#
        #expect(try painted([Self.request, Self.reply, Self.card("cq-0123456789abcdef"), toOwner])
            == ["2 with Beta", "card", "Done, as you chose."])
        #expect(try painted([Self.request, Self.reply, typed, toOwner]) == ["2 with Beta", "status?", "Done, as you chose."])
    }
}
