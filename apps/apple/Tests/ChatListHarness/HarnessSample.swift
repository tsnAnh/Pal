import Foundation

enum HarnessTag {
    static func parse(_ text: String) -> Int? {
        guard text.hasPrefix("["), let close = text.firstIndex(of: "]") else { return nil }
        return Int(text[text.index(after: text.startIndex)..<close])
    }
}

struct HarnessSpan: Equatable, Sendable {
    var minY: Double
    var maxY: Double
}

struct HarnessSample: Sendable {
    var rows: [Int: HarnessSpan] = [:]
    var top = 0.0
    var bottom = 0.0
    var offset = 0.0
    var content = 0.0
    var viewport = 0.0
    var topInset = 0.0
    var bottomInset = 0.0
    var hasScroll = false

    func isVisible(_ span: HarnessSpan) -> Bool {
        span.maxY > top + 0.5 && span.minY < bottom - 0.5
    }

    func isFullyVisible(_ span: HarnessSpan) -> Bool {
        span.minY >= top - 0.5 && span.maxY <= bottom + 0.5
    }

    var visibleTags: [Int] {
        rows.filter { isVisible($0.value) }.sorted { $0.value.minY < $1.value.minY }.map(\.key)
    }

    var hasContent: Bool { rows.values.contains { isVisible($0) } }

    var blank: Double {
        var cursor = top
        var gap = 0.0
        for span in rows.values.filter({ isVisible($0) }).sorted(by: { $0.minY < $1.minY }) {
            gap = max(gap, span.minY - cursor)
            cursor = max(cursor, span.maxY)
        }
        return max(gap, bottom - cursor)
    }

    var distanceFromBottom: Double {
        hasScroll ? content - viewport + bottomInset - offset : .infinity
    }

    var signature: [Double] {
        let positions = rows.sorted { $0.key < $1.key }.flatMap { [Double($0.key), ($0.value.minY * 100).rounded(), ($0.value.maxY * 100).rounded()] }
        return positions + [offset, content, viewport, bottom]
    }

    var topmostFullyVisible: (tag: Int, span: HarnessSpan)? {
        rows.filter { isFullyVisible($0.value) && isVisible($0.value) }
            .min { $0.value.minY < $1.value.minY }
            .map { ($0.key, $0.value) }
    }

    func bottomGap(ofNewest tag: Int) -> Double? {
        rows[tag].map { bottom - $0.maxY }
    }
}
