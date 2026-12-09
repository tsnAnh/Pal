import PalProtocol

extension ChatTimelineRow {
    static func rows(of wire: TimelineEntryWire, parts: [(key: RowKey, item: TranscriptItem)]) -> [ChatTimelineRow] {
        parts.enumerated().map { index, part in
            ChatTimelineRow(
                id: part.key, item: part.item, entryID: wire.id, rowID: wire.rowID,
                agentReaction: index == parts.count - 1 ? wire.agentReaction : nil
            )
        }
    }
}
