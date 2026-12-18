import Foundation
import PalChat

@testable import Pal

enum HarnessFixture {
    static let sentence = "The scheduler picks the next job by priority, then by age, then by owner, and skips any job whose dependencies are not done."

    static func body(_ tag: Int) -> String {
        let prefix = "[\(tag)] "
        switch abs(tag) % 7 {
        case 0: return prefix + "Done."
        case 1: return prefix + sentence
        case 2: return prefix + [sentence, sentence, sentence].joined(separator: " ")
        case 3: return prefix + (0..<3).map { _ in sentence }.joined(separator: "\n\n")
        case 4: return prefix + sentence + " " + sentence
        case 5: return prefix + (0..<4).map { _ in [sentence, sentence].joined(separator: " ") }.joined(separator: "\n\n")
        default: return prefix + "Yes, that is fixed on main."
        }
    }

    static func tall(_ tag: Int) -> String {
        "[\(tag)] " + (0..<8).map { _ in [sentence, sentence, sentence, sentence].joined(separator: " ") }.joined(separator: "\n\n")
    }

    static func assistant(_ tag: Int, text: String? = nil, streaming: Bool = false) -> TranscriptItem {
        rebuildAssistant("a\(tag)", text ?? body(tag), streaming: streaming, at: rebuildAt(Double(tag) * 95))
    }

    static func user(_ tag: Int, delivery: TranscriptItem.Delivery = .sent) -> TranscriptItem {
        rebuildUser("u\(tag)", "[\(tag)] Please check the nightly job and tell me what changed.", delivery: delivery, at: rebuildAt(Double(tag) * 95))
    }

    static func tag(of item: TranscriptItem) -> Int? {
        switch item.content {
        case .user(let text, _): HarnessTag.parse(text)
        case .assistant(let text, _, _): HarnessTag.parse(text)
        default: nil
        }
    }

    static func world(count: Int, running: Bool = false, streamingTail: Bool = false, older: OlderState = .start) -> RebuildWorld {
        var world = RebuildWorld()
        world.rows.removeAll()
        world.isRunning = running
        world.older = older
        for tag in 0..<count {
            world.append(assistant(tag, streaming: streamingTail && tag == count - 1))
        }
        return world
    }

    static func tallTailWorld(count: Int = 160) -> RebuildWorld {
        var world = RebuildWorld()
        world.rows.removeAll()
        world.isRunning = false
        world.older = .start
        for tag in 0..<count {
            world.append(assistant(tag, text: tag >= count - 8 ? tall(tag) : body(tag)))
        }
        return world
    }

    static func prependedHistory(count: Int, before first: Int) -> [TranscriptItem] {
        ((first - count)..<first).map { assistant($0) }
    }

    static func nextTag(in world: RebuildWorld) -> Int {
        (world.rows.compactMap { tag(of: $0.item) }.max() ?? -1) + 1
    }

    static func streamedText(tag: Int, step: Int) -> String {
        var text = "[\(tag)] Looking into it now."
        for index in 0..<step {
            text += index.isMultiple(of: 5) ? "\n\n" : " "
            text += "Step \(index + 1): " + String(sentence.prefix(70 + (index % 4) * 15))
        }
        return text
    }

    static func tailSlice(_ world: RebuildWorld, count: Int = 40) -> RebuildWorld {
        var slice = world
        slice.rows = Array(world.rows.suffix(count))
        slice.older = .start
        return slice
    }

    static func tailKey(_ world: RebuildWorld) -> String {
        let running = world.isRunning ? "running" : "idle"
        switch world.rows.last?.item.content {
        case .user(_, let delivery): return "user.\(delivery)|\(running)"
        case .assistant(_, _, let streaming): return "assistant.\(streaming ? "streaming" : "done")|\(running)"
        default: return "other|\(running)"
        }
    }
}
