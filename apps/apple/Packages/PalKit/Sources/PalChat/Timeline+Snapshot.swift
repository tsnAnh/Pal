import Foundation
import PalProtocol

extension Timeline {
    func snapshot(version: UInt64, links: [BotThreadLink]) -> TimelineSnapshot {
        let folded = folded(links: links)
        return TimelineSnapshot(
            version: version,
            sessionID: live.sessionID,
            rows: folded.filter(Self.isShown),
            older: older.state,
            isRunning: live.isRunning,
            pendingPrompts: live.pendingPrompts,
            hasPendingConnection: !live.pendingConnections().isEmpty,
            lastError: live.lastError,
            executionGeneration: live.executionGeneration,
            runningToolName: live.runningToolName,
            streamingText: live.streamingText,
            forwardedKeys: forwarded,
            offerAnchors: OfferAnchors.find(in: folded, isRunning: live.isRunning)
        )
    }

    func folded(links: [BotThreadLink]) -> [ChatTimelineRow] {
        BotExchangeFold.fold(placed(), links: links, isShown: Self.isShown)
    }
}

struct OfferAnchors {
    private static let toolNames: Set<String> = ["cronjob_manage", "tool_call"]

    private struct OpenCall {
        let id: String
        var row: RowKey?
        var isAnswered = false
    }

    private var anchors: [String: RowKey] = [:]
    private var open: [OpenCall] = []
    private var lastShown: RowKey?

    static func find(in rows: [ChatTimelineRow], isRunning: Bool) -> [String: RowKey] {
        var search = OfferAnchors()
        for row in rows { search.read(row) }
        for call in search.open where call.isAnswered || !isRunning { search.anchors[call.id] = call.row }
        return search.anchors
    }

    private mutating func read(_ row: ChatTimelineRow) {
        if case .tool(let call) = row.item.content, Self.toolNames.contains(call.name) {
            open.append(OpenCall(id: call.toolID, row: lastShown))
            return
        }
        if row.item.isUser { closeAnswered() }
        guard Timeline.isShown(row) else { return }
        lastShown = row.id
        guard row.item.isAssistant else { return }
        for index in open.indices {
            open[index].row = row.id
            open[index].isAnswered = true
        }
    }

    private mutating func closeAnswered() {
        for call in open where call.isAnswered { anchors[call.id] = call.row }
        open.removeAll(where: \.isAnswered)
    }
}
