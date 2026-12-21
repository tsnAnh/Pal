import Foundation

public enum ConnectChip: Hashable, Sendable {
    case all
    case thisDevice
    case category(String)
}

public struct ConnectChipBar: Equatable, Sendable {
    public static let visibleCategoryLimit = 3

    public let leading: [String]
    public let more: [String]

    public init(rows: [ConnectListRow], categories: [String]) {
        var counts: [String: Int] = [:]
        for row in rows where !row.isOnDesk { counts[row.category, default: 0] += 1 }
        var order: [String: Int] = [:]
        for (index, name) in categories.enumerated() { order[name] = index }
        let ranked = counts.keys.sorted { lhs, rhs in
            let (left, right) = (counts[lhs] ?? 0, counts[rhs] ?? 0)
            if left != right { return left > right }
            let (leftRank, rightRank) = (order[lhs] ?? Int.max, order[rhs] ?? Int.max)
            return leftRank != rightRank ? leftRank < rightRank : lhs < rhs
        }
        leading = Array(ranked.prefix(Self.visibleCategoryLimit))
        more = Array(ranked.dropFirst(Self.visibleCategoryLimit))
    }

    public func moreIsSelected(_ chip: ConnectChip) -> Bool {
        if case .category(let name) = chip { more.contains(name) } else { false }
    }

    public func offers(_ chip: ConnectChip) -> Bool {
        guard case .category(let name) = chip else { return true }
        return leading.contains(name) || more.contains(name)
    }
}

public struct ConnectSection: Identifiable, Equatable, Sendable {
    public enum Kind: Hashable, Sendable {
        case thisDevice
        case category(String)
        case results

        public var chip: ConnectChip? {
            switch self {
            case .results: nil
            case .thisDevice: .thisDevice
            case .category(let name): .category(name)
            }
        }
    }

    public let kind: Kind
    public let title: String
    public let rows: [ConnectListRow]
    public let total: Int

    public init(kind: Kind, title: String, rows: [ConnectListRow] = [], total: Int? = nil) {
        self.kind = kind
        self.title = title
        self.rows = rows
        self.total = total ?? rows.count
    }

    public var id: String {
        switch kind {
        case .thisDevice: "this-device"
        case .category(let name): "category-\(name)"
        case .results: "results"
        }
    }

    public var hasViewAll: Bool { total > ConnectAppsLayout.collapsedRowLimit }

    public func visibleCount(expanded: Bool) -> Int { ConnectAppsLayout.visibleCount(total: total, expanded: expanded) }

    public var shelfRows: ArraySlice<ConnectListRow> { rows.prefix(ConnectAppsLayout.shelfCardLimit) }
}

public enum ConnectAppsLayout {
    public static let collapsedRowLimit = 6
    public static let shelfCardLimit = 6

    public static func visibleCount(total: Int, expanded: Bool) -> Int {
        expanded ? total : min(total, collapsedRowLimit)
    }

    public static func desk(rows: [ConnectListRow]) -> [ConnectListRow] {
        rows.filter(\.isOnDesk)
    }

    public static func sections(
        rows: [ConnectListRow], categories: [String], chip: ConnectChip, isSearching: Bool, device: (title: String, count: Int)
    ) -> [ConnectSection] {
        if isSearching {
            return rows.isEmpty ? [] : [ConnectSection(kind: .results, title: String(localized: "Results"), rows: rows)]
        }
        switch chip {
        case .thisDevice:
            return device.count > 0 ? [ConnectSection(kind: .thisDevice, title: device.title, total: device.count)] : []
        case .all:
            return grouped(rows.filter { !$0.isOnDesk }, categories: categories)
        case .category(let name):
            return grouped(rows.filter { !$0.isOnDesk && $0.category == name }, categories: categories)
        }
    }

    private static func grouped(_ rows: [ConnectListRow], categories: [String]) -> [ConnectSection] {
        let extra = Set(rows.map(\.category)).subtracting(categories).sorted()
        return (categories + extra).compactMap { category in
            let inCategory = rows.filter { $0.category == category }
            return inCategory.isEmpty ? nil : ConnectSection(kind: .category(category), title: category, rows: inCategory)
        }
    }
}

public enum ConnectCountLine {
    public static func text(connectors: Int) -> String {
        connectors == 1 ? String(localized: "1 connector") : String(localized: "\(connectors) connectors")
    }
}

public struct ConnectNavigation: Equatable, Sendable {
    public enum Screen: Sendable {
        case apps
        case installed
    }

    public enum CancelAction: Sendable {
        case closePanel
        case back
    }

    public private(set) var screen = Screen.apps

    public init() {}

    public mutating func showInstalled() { screen = .installed }

    public mutating func back() { screen = .apps }

    public var showsPanelClose: Bool { screen == .apps }

    public var showsBack: Bool { screen == .installed }

    public var cancelAction: CancelAction { showsBack ? .back : .closePanel }

    public var liveCancelActions: Int { (showsPanelClose ? 1 : 0) + (showsBack ? 1 : 0) }
}
