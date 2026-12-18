public struct SlashSelection: Sendable, Equatable {
    private var id: String?

    public init() {}

    public func item(in items: [SlashItem]) -> SlashItem? {
        items.first { $0.id == id } ?? items.first
    }
    public mutating func move(_ step: Int, in items: [SlashItem]) {
        guard !items.isEmpty else { return }
        let current = items.firstIndex { $0.id == id } ?? 0
        id = items[min(max(current + step, 0), items.count - 1)].id
    }

    public mutating func reset() { id = nil }
}
