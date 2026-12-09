import Foundation

struct MoveBag: Sendable {
    private struct Key: Hashable, Sendable {
        let seed: UInt64
        let count: Int
        let index: Int
    }

    static let attempts = 256
    private static let cache = SolidCache<Key, [Int]>(capacity: 64)

    let seed: UInt64
    let count: Int

    init(seed: UInt64, count: Int) {
        precondition(count >= 3, "a move bag needs at least three moves to avoid repeats")
        self.seed = seed
        self.count = count
    }

    func bag(_ index: Int) -> [Int] {
        precondition(index >= 0, "bag index must not be negative")
        return Self.cache.value(for: Key(seed: seed, count: count, index: index)) { build(index) }
    }

    func move(at position: Int) -> Int {
        bag(position / count)[position % count]
    }

    private func build(_ index: Int) -> [Int] {
        var generator = SplitMix64(seed: seed ^ ((UInt64(index) &+ 1) &* 0x9E37_79B9_7F4A_7C15))
        let previous: [Int]? = index > 0 ? bag(index - 1) : nil
        let lastBeforePrevious: Int? = index > 1 ? bag(index - 2).last : nil
        let blocked: Set<Int> = previous.map { pairs($0, after: lastBeforePrevious) } ?? []
        var candidate = shuffled(&generator)
        var attempt = 1
        while attempt < Self.attempts, !accepts(candidate, after: previous?.last, blocked: blocked) {
            candidate = shuffled(&generator)
            attempt += 1
        }
        if let last = previous?.last, candidate[0] == last { candidate.swapAt(0, 1) }
        return candidate
    }

    private func accepts(_ order: [Int], after last: Int?, blocked: Set<Int>) -> Bool {
        guard let last else { return true }
        return order[0] != last && pairs(order, after: last).isDisjoint(with: blocked)
    }

    private func pairs(_ order: [Int], after last: Int?) -> Set<Int> {
        let sequence = last.map { [$0] + order } ?? order
        var result = Set<Int>()
        for (first, second) in zip(sequence, sequence.dropFirst()) { result.insert(first * count + second) }
        return result
    }

    private func shuffled(_ generator: inout SplitMix64) -> [Int] {
        var order = Array(0..<count)
        for position in stride(from: count - 1, through: 1, by: -1) {
            order.swapAt(position, Int(generator.next() % UInt64(position + 1)))
        }
        return order
    }
}
