import PalProtocol

extension Timeline {
    static func legacyEntries(_ messages: [WireMessage]) -> [TimelineEntryWire] {
        messages.enumerated().compactMap { index, message in
            let id = message.messageUID ?? message.rowID.map { "r:\($0)" } ?? "l:\(index)"
            let text = message.plainText
            switch message.role {
            case "user":
                guard message.displayKind != "hidden" else { return nil }
                return TimelineEntryWire(
                    id: id, role: .user, text: text, timestamp: message.timestamp,
                    displayKind: message.displayKind, displayMetadata: message.displayMetadata, rowID: message.rowID
                )
            case "assistant":
                guard !text.isEmpty else { return nil }
                return TimelineEntryWire(
                    id: id, role: .assistant, text: text, reasoning: message.reasoning,
                    timestamp: message.timestamp, displayKind: message.displayKind, displayMetadata: message.displayMetadata, rowID: message.rowID
                )
            case "tool":
                let callID = message.toolCallID ?? id
                return TimelineEntryWire(
                    id: message.rowID.map { "r:\($0)" } ?? "t:\(callID)", role: .assistant, text: "",
                    timestamp: message.timestamp, rowID: message.rowID,
                    tools: [TimelineToolWire(callID: callID, name: message.name ?? "", result: .string(text))]
                )
            default:
                return nil
            }
        }
    }
}
