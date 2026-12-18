import Foundation

public struct SidebarSection: Sendable, Equatable, Identifiable {
    public let groupID: String?
    public let name: String?
    public let bots: [String]
    public let isCollapsed: Bool
    public let hasUnread: Bool

    public var id: String { groupID ?? "ungrouped" }
}

public struct SidebarRow: Sendable, Equatable {
    public let name: String
    public let lastActive: Date?
    public let isUnread: Bool

    public init(name: String, lastActive: Date? = nil, isUnread: Bool = false) {
        self.name = name
        self.lastActive = lastActive
        self.isUnread = isUnread
    }
}

public struct SidebarLayout: Sendable {
    private var isHeld = false
    private var shown: [String: [String]] = [:]

    public init() {}

    public mutating func hold(_ held: Bool) -> Bool {
        defer { isHeld = held }
        return isHeld != held
    }

    public mutating func sections(
        groups: SidebarGroups,
        rows: [SidebarRow],
        releasingHold: Bool = false
    ) -> [SidebarSection] {
        let order = rows.map(\.name)
        let present = Set(order)
        let lastActive = Dictionary(rows.compactMap { row in row.lastActive.map { (row.name, $0) } }, uniquingKeysWith: { first, _ in first })
        let unread = Set(rows.filter(\.isUnread).map(\.name))
        let held = isHeld && !releasingHold
        var next: [String: [String]] = [:]
        var assigned = Set<String>()
        var sections: [SidebarSection] = []
        for group in groups.groups {
            let members = group.bots.filter { present.contains($0) && assigned.insert($0).inserted }
            guard !members.isEmpty else { continue }
            let names = arranged(group, members: members, order: order, lastActive: lastActive, held: held)
            next[group.id] = names
            sections.append(SidebarSection(
                groupID: group.id, name: group.name, bots: names,
                isCollapsed: group.isCollapsed, hasUnread: !unread.isDisjoint(with: names)
            ))
        }
        let ungrouped = order.filter { !assigned.contains($0) }
        let names = held ? stable(shown[Self.ungroupedKey] ?? [], fallback: ungrouped) : ungrouped
        next[Self.ungroupedKey] = names
        if !names.isEmpty {
            sections.append(SidebarSection(
                groupID: nil, name: nil, bots: names,
                isCollapsed: groups.isUngroupedCollapsed, hasUnread: !unread.isDisjoint(with: names)
            ))
        }
        shown = next
        return sections
    }

    private static let ungroupedKey = ""

    private func arranged(
        _ group: SidebarGroup, members: [String], order: [String], lastActive: [String: Date], held: Bool
    ) -> [String] {
        let memberSet = Set(members)
        let risen = order.filter { name in
            guard memberSet.contains(name) else { return false }
            guard let since = group.arrangedAt else { return true }
            return lastActive[name].map { $0 > since } ?? false
        }
        let fresh = risen + members.filter { !risen.contains($0) }
        return held ? stable(shown[group.id] ?? [], fallback: fresh) : fresh
    }

    private func stable(_ previous: [String], fallback: [String]) -> [String] {
        let wanted = Set(fallback)
        let kept = previous.filter(wanted.contains)
        let keptSet = Set(kept)
        return kept + fallback.filter { !keptSet.contains($0) }
    }
}
