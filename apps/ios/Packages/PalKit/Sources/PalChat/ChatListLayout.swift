import Foundation

public struct ChatRowAnchor: Sendable, Equatable {
    public var rowID: String
    public var fromRowEnd: Double

    public init(rowID: String, fromRowEnd: Double) {
        self.rowID = rowID
        self.fromRowEnd = fromRowEnd
    }
}

public struct ChatListViewport: Sendable, Equatable {
    public var width: Double
    public var height: Double
    public var insetTop: Double
    public var insetBottom: Double

    public init(width: Double = 0, height: Double = 0, insetTop: Double = 0, insetBottom: Double = 0) {
        self.width = width
        self.height = height
        self.insetTop = insetTop
        self.insetBottom = insetBottom
    }

    public var visibleHeight: Double { max(0, height - insetTop - insetBottom) }
}

public struct ChatListLayout: Sendable, Equatable {
    public enum Mode: Sendable, Equatable {
        case following
        case reading(ChatRowAnchor)
    }

    public static let atBottomTolerance = 1.0
    public static let jumpButtonDistance = 24.0
    public static let olderLeadViewports = 2.0
    public static let fallbackHeight = 80.0
    public static let minimumEstimate = 20.0

    public private(set) var ids: [String] = []
    public private(set) var mode = Mode.following
    public private(set) var viewport = ChatListViewport()
    public private(set) var unseen = 0

    private var unanchored: Set<String> = []
    private var messageIDs: [String] = []
    private var positions: [String: Int] = [:]
    private var heights: [Double] = []
    private var stale: [Bool] = []
    private var tops: [Double] = [0]
    private var measuredTotal = 0.0
    private var measuredCount = 0

    public init() {}

    public var contentHeight: Double { tops[tops.count - 1] }
    public var leadingSpace: Double { max(0, viewport.visibleHeight - contentHeight) }
    public var documentHeight: Double { leadingSpace + contentHeight }
    public var minOffset: Double { -viewport.insetTop }
    public var maxOffset: Double { max(minOffset, documentHeight + viewport.insetBottom - viewport.height) }

    public var offset: Double {
        switch mode {
        case .following: maxOffset
        case .reading(let anchor): clamp(rawOffset(for: anchor))
        }
    }

    public var isFollowing: Bool { mode == .following }
    public var distanceFromBottom: Double { max(0, maxOffset - offset) }
    public var showsJumpButton: Bool { !isFollowing && distanceFromBottom > Self.jumpButtonDistance }
    public var wantsOlder: Bool { offset + viewport.insetTop - leadingSpace < viewport.visibleHeight * Self.olderLeadViewports }

    public func top(of index: Int) -> Double { leadingSpace + tops[index] }
    public func height(of index: Int) -> Double { heights[index] }
    public func needsMeasure(_ index: Int) -> Bool { stale[index] }
    public func index(of id: String) -> Int? { positions[id] }

    public func indices(from minY: Double, to maxY: Double) -> Range<Int> {
        guard !ids.isEmpty, maxY > minY else { return 0..<0 }
        let lower = rowIndex(at: minY - leadingSpace)
        let upper = rowIndex(at: maxY - leadingSpace)
        return lower..<min(ids.count, upper + 1)
    }

    public mutating func setViewport(_ next: ChatListViewport) {
        guard next != viewport else { return }
        if abs(next.width - viewport.width) > 0.5 { stale = Array(repeating: true, count: ids.count) }
        viewport = next
    }

    public mutating func setRows(
        _ next: [String], unanchored: Set<String> = [], messageIDs: [String]? = nil, estimate: (String) -> Double? = { _ in nil }
    ) {
        self.unanchored = unanchored
        let nextMessages = messageIDs ?? next
        defer { self.messageIDs = nextMessages }
        guard next != ids else { return }
        let previous = ids
        let previousTops = tops
        var nextHeights: [Double] = []
        var nextStale: [Bool] = []
        nextHeights.reserveCapacity(next.count)
        nextStale.reserveCapacity(next.count)
        for id in next {
            if let index = positions[id] {
                nextHeights.append(heights[index])
                nextStale.append(stale[index])
            } else {
                nextHeights.append(estimate(id) ?? averageHeight)
                nextStale.append(true)
            }
        }
        if case .reading(let anchor) = mode {
            unseen += Self.appended(after: self.messageIDs, in: nextMessages)
            let surviving = Set(next)
            if !surviving.contains(anchor.rowID) {
                if let replacement = Self.survivor(of: anchor, previous: previous, previousTops: previousTops, next: surviving) {
                    mode = .reading(replacement)
                } else {
                    follow()
                }
            }
        }
        ids = next
        positions = Dictionary(uniqueKeysWithValues: next.enumerated().map { ($1, $0) })
        heights = nextHeights
        stale = nextStale
        rebuildTops()
    }

    @discardableResult
    public mutating func setHeight(_ height: Double, at index: Int) -> Bool {
        let wasStale = stale[index]
        stale[index] = false
        if wasStale, height >= Self.minimumEstimate {
            measuredTotal += height
            measuredCount += 1
        }
        guard abs(heights[index] - height) > 0.25 else { return false }
        heights[index] = height
        rebuildTops()
        return true
    }

    public mutating func invalidate(_ index: Int) {
        stale[index] = true
    }

    public mutating func userScrolled(to offset: Double) {
        if offset >= maxOffset - Self.atBottomTolerance {
            follow()
        } else if let anchor = anchor(at: offset) {
            mode = .reading(anchor)
        }
    }

    public mutating func follow() {
        mode = .following
        unseen = 0
    }

    public mutating func reveal(_ id: String) {
        guard let index = positions[id] else { return }
        mode = .reading(ChatRowAnchor(rowID: id, fromRowEnd: -(heights[index] + viewport.visibleHeight) / 2))
    }

    public mutating func normalizeAnchor() {
        guard case .reading(let current) = mode else { return }
        let desired = rawOffset(for: current)
        // Insets can temporarily make the reader's position unreachable without changing their intent.
        guard desired == clamp(desired), let anchor = anchor(at: desired) else { return }
        mode = .reading(anchor)
    }

    private var averageHeight: Double {
        measuredCount > 0 ? measuredTotal / Double(measuredCount) : Self.fallbackHeight
    }

    private func clamp(_ value: Double) -> Double {
        min(max(value, minOffset), maxOffset)
    }

    private func rawOffset(for anchor: ChatRowAnchor) -> Double {
        guard let index = positions[anchor.rowID] else { return maxOffset }
        return top(of: index) + heights[index] + anchor.fromRowEnd - viewport.insetTop
    }

    private func anchor(at offset: Double) -> ChatRowAnchor? {
        guard !ids.isEmpty else { return nil }
        let visibleTop = offset + viewport.insetTop
        let visibleBottom = visibleTop + viewport.visibleHeight
        var index = rowIndex(at: visibleTop - leadingSpace)
        if top(of: index) < visibleTop, index + 1 < ids.count, top(of: index + 1) < visibleBottom { index += 1 }
        while unanchored.contains(ids[index]), index + 1 < ids.count { index += 1 }
        return ChatRowAnchor(rowID: ids[index], fromRowEnd: visibleTop - top(of: index + 1))
    }

    private func rowIndex(at y: Double) -> Int {
        var low = 0
        var high = ids.count - 1
        while low < high {
            let middle = (low + high + 1) / 2
            if tops[middle] <= y { low = middle } else { high = middle - 1 }
        }
        return low
    }

    private mutating func rebuildTops() {
        var running = 0.0
        tops = [0]
        tops.reserveCapacity(heights.count + 1)
        for height in heights {
            running += height
            tops.append(running)
        }
    }

    private static func appended(after previous: [String], in next: [String]) -> Int {
        guard let last = previous.last, let index = next.lastIndex(of: last) else { return 0 }
        let known = Set(previous)
        return next[(index + 1)...].count { !known.contains($0) }
    }

    private static func survivor(of anchor: ChatRowAnchor, previous: [String], previousTops: [Double], next: Set<String>) -> ChatRowAnchor? {
        guard let index = previous.firstIndex(of: anchor.rowID) else { return nil }
        let visibleTop = previousTops[index + 1] + anchor.fromRowEnd
        let order = Array(previous.indices[(index + 1)...]) + previous.indices[..<index].reversed()
        guard let kept = order.first(where: { next.contains(previous[$0]) }) else { return nil }
        return ChatRowAnchor(rowID: previous[kept], fromRowEnd: visibleTop - previousTops[kept + 1])
    }
}
