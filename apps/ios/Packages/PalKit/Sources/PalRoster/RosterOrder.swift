import Foundation

public struct RosterOrder: Sendable {
    public struct Entry: Sendable {
        public let name: String
        public let displayName: String
        public let lastActive: Date?

        public init(name: String, displayName: String, lastActive: Date?) {
            self.name = name
            self.displayName = displayName
            self.lastActive = lastActive
        }
    }

    private var isHeld = false
    private var shown: [String] = []
    private var lastKnown: [String: Date] = [:]

    public init() {}

    public mutating func hold(_ held: Bool) -> Bool {
        defer { isHeld = held }
        return isHeld != held
    }

    public mutating func arrange(_ entries: [Entry]) -> [String] {
        let present = Set(entries.map(\.name))
        lastKnown = lastKnown.filter { present.contains($0.key) }
        for case let (name, date?) in entries.map({ ($0.name, $0.lastActive) }) { lastKnown[name] = date }
        let target = entries.sorted(by: precedes).map(\.name)
        if isHeld {
            let alreadyShown = Set(shown)
            shown = shown.filter(present.contains) + target.filter { !alreadyShown.contains($0) }
        } else {
            shown = target
        }
        return shown
    }

    private func precedes(_ lhs: Entry, _ rhs: Entry) -> Bool {
        switch (lastKnown[lhs.name], lastKnown[rhs.name]) {
        case let (left?, right?) where left != right: return left > right
        case (_?, nil): return true
        case (nil, _?): return false
        default:
            let byTitle = lhs.displayName.localizedStandardCompare(rhs.displayName)
            return byTitle == .orderedSame ? lhs.name < rhs.name : byTitle == .orderedAscending
        }
    }
}
