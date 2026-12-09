import Foundation
import PalProtocol

public struct SidebarGroup: Sendable, Equatable, Identifiable {
    public let id: String
    public var name: String
    public var isCollapsed: Bool
    public var bots: [String]
    public var arrangedAt: Date?

    public init(id: String, name: String, isCollapsed: Bool = false, bots: [String] = [], arrangedAt: Date? = nil) {
        self.id = id
        self.name = name
        self.isCollapsed = isCollapsed
        self.bots = bots
        self.arrangedAt = arrangedAt
    }
}

public struct SidebarGroups: Sendable, Equatable {
    public enum Stored: Sendable, Equatable {
        case absent
        case groups(SidebarGroups)
        case unreadable

        public var groupsOrEmpty: SidebarGroups {
            if case .groups(let groups) = self { groups } else { SidebarGroups() }
        }
    }

    public static let metaKey = "sidebarGroups"
    public static let maximumNameLength = 40
    public static let maximumGroups = 30
    private static let version = 1

    public var groups: [SidebarGroup]
    public var isUngroupedCollapsed: Bool

    public init(groups: [SidebarGroup] = [], isUngroupedCollapsed: Bool = false) {
        self.groups = groups
        self.isUngroupedCollapsed = isUngroupedCollapsed
    }

    public static func validName(_ proposed: String) -> String? {
        let name = proposed.trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty || name.count > maximumNameLength ? nil : name
    }

    public func groupID(of bot: String) -> String? {
        groups.first { $0.bots.contains(bot) }?.id
    }

    public func group(named name: String) -> SidebarGroup? {
        groups.first { $0.name.localizedCaseInsensitiveCompare(name) == .orderedSame }
    }

    @discardableResult
    public mutating func createGroup(named proposed: String, with bot: String, makeID: () -> String = { UUID().uuidString }) -> String? {
        guard let name = Self.validName(proposed) else { return nil }
        if let existing = group(named: name) {
            assign(bot, to: existing.id)
            return existing.id
        }
        guard groups.count < Self.maximumGroups else { return nil }
        let id = makeID()
        groups.append(SidebarGroup(id: id, name: name))
        assign(bot, to: id)
        return id
    }

    public mutating func assign(_ bot: String, to groupID: String?) {
        removeMember(bot)
        if let position = groups.firstIndex(where: { $0.id == groupID }) { groups[position].bots.append(bot) }
        pruneEmpty()
    }

    public mutating func place(_ bot: String, in groupID: String, before anchor: String?, displayed: [String], now: Date) {
        guard groups.contains(where: { $0.id == groupID }) else { return }
        removeMember(bot)
        guard let position = groups.firstIndex(where: { $0.id == groupID }) else { return }
        var arranged = displayed.filter { $0 != bot }
        arranged.insert(bot, at: anchor.flatMap { arranged.firstIndex(of: $0) } ?? arranged.count)
        let absent = groups[position].bots.filter { !arranged.contains($0) }
        groups[position].bots = arranged + absent
        groups[position].arrangedAt = now
        pruneEmpty()
    }

    @discardableResult
    public mutating func rename(_ groupID: String, to proposed: String) -> Bool {
        guard let name = Self.validName(proposed), let position = groups.firstIndex(where: { $0.id == groupID }) else { return false }
        groups[position].name = name
        return true
    }

    public mutating func delete(_ groupID: String) {
        groups.removeAll { $0.id == groupID }
    }

    public mutating func toggleCollapsed(_ groupID: String?) {
        guard let groupID else {
            isUngroupedCollapsed.toggle()
            return
        }
        guard let position = groups.firstIndex(where: { $0.id == groupID }) else { return }
        groups[position].isCollapsed.toggle()
    }

    private mutating func removeMember(_ bot: String) {
        for position in groups.indices { groups[position].bots.removeAll { $0 == bot } }
    }

    private mutating func pruneEmpty() {
        groups.removeAll { $0.bots.isEmpty }
    }
}

extension SidebarGroups {
    public static func stored(in fields: [String: JSONValue]) -> Stored {
        guard let raw = fields[metaKey] else { return .absent }
        guard case .object(let object) = raw, object["v"]?.intValue == version,
              let rawGroups = object["groups"]?.arrayValue
        else { return .unreadable }
        var seen = Set<String>()
        var groups: [SidebarGroup] = []
        for entry in rawGroups {
            guard let id = entry["id"]?.stringValue, !id.isEmpty, let name = entry["name"]?.stringValue,
                  let bots = entry["bots"]?.arrayValue?.compactMap(\.stringValue)
            else { return .unreadable }
            let members = bots.filter { seen.insert($0).inserted }
            groups.append(SidebarGroup(
                id: id,
                name: name,
                isCollapsed: entry["collapsed"]?.boolValue ?? false,
                bots: members,
                arrangedAt: entry["arranged_at"]?.numberValue.map { Date(timeIntervalSince1970: $0) }
            ))
        }
        return .groups(SidebarGroups(groups: groups, isUngroupedCollapsed: object["ungrouped_collapsed"]?.boolValue ?? false))
    }

    public func writing(into fields: [String: JSONValue]) -> [String: JSONValue] {
        var next = fields
        if groups.isEmpty && !isUngroupedCollapsed {
            next.removeValue(forKey: Self.metaKey)
        } else {
            next[Self.metaKey] = encoded
        }
        return next
    }

    private var encoded: JSONValue {
        .object([
            "v": .int(Self.version),
            "ungrouped_collapsed": .bool(isUngroupedCollapsed),
            "groups": .array(groups.map { group in
                var object: [String: JSONValue] = [
                    "id": .string(group.id),
                    "name": .string(group.name),
                    "collapsed": .bool(group.isCollapsed),
                    "bots": .array(group.bots.map(JSONValue.string)),
                ]
                if let arrangedAt = group.arrangedAt { object["arranged_at"] = .double(arrangedAt.timeIntervalSince1970) }
                return .object(object)
            }),
        ])
    }
}
