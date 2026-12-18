import Foundation
import SwiftUI
import Testing
@testable import PalDesign

private let moves = LoadingMoves.all
private let moveCount = moves.count
private let moveSeeds: [UInt64] = [0, 1, 2, 434, 0xDEAD_BEEF, .max]

private func isFacing(_ pose: AvatarPose, tolerance: Double = 1e-6) -> Bool {
    allFields.allSatisfy { abs(pose[keyPath: $0] - AvatarPose.facing[keyPath: $0]) <= tolerance }
}

private func adjacentPairs(_ order: ArraySlice<Int>) -> Set<[Int]> {
    let list = Array(order)
    return Set(zip(list, list.dropFirst()).map { [$0, $1] })
}

@Suite("Loading moves")
struct LoadingMoveTests {
    @Test("twenty-six distinct moves, each between 1.5 and 4.5 seconds")
    func catalogue() {
        #expect(moveCount == 26)
        #expect(Set(moves.map(\.name)).count == moveCount)
        for move in moves {
            #expect((1.5...4.5).contains(move.duration), "\(move.name) lasts \(move.duration)")
        }
    }

    @Test("every move starts and ends on the neutral facing pose", arguments: moves.map(\.name))
    func neutralAtBothEnds(name: String) throws {
        let move = try #require(moves.first { $0.name == name })
        #expect(move.keys.first?.time == 0)
        #expect(isFacing(move.pose(at: 0)), "\(name) does not start neutral")
        #expect(isFacing(move.pose(at: move.duration)), "\(name) does not end neutral")
    }

    @Test("eyes stay between a speck and a wide stare", arguments: moves.map(\.name))
    func eyeRange(name: String) throws {
        let move = try #require(moves.first { $0.name == name })
        for t in samples(0...move.duration, step: 0.02) {
            let pose = move.pose(at: t)
            #expect((0.25...1.7).contains(pose.eyeScale * pose.eyeScaleL), "\(name) left eye at \(t)")
            #expect((0.25...1.7).contains(pose.eyeScale * pose.eyeScaleR), "\(name) right eye at \(t)")
            #expect((0.55...1.5).contains(pose.eyeSpread), "\(name) spread at \(t)")
            #expect((0...1).contains(pose.eyeOpen), "\(name) openness at \(t)")
        }
    }
}

@Suite("Move bag order")
struct MoveBagTests {
    @Test("each bag plays every move exactly once", arguments: moveSeeds)
    func permutation(seed: UInt64) {
        let bag = MoveBag(seed: seed, count: moveCount)
        for index in 0..<100 {
            #expect(bag.bag(index).sorted() == Array(0..<moveCount), "bag \(index)")
        }
    }

    @Test("the same move never plays twice in a row, reshuffles included", arguments: moveSeeds)
    func noRepeats(seed: UInt64) {
        let bag = MoveBag(seed: seed, count: moveCount)
        let played = (0..<(moveCount * 100)).map { bag.move(at: $0) }
        for (position, pair) in zip(played, played.dropFirst()).enumerated() {
            #expect(pair.0 != pair.1, "repeat at \(position)")
        }
    }

    @Test("no adjacent pair repeats from one bag to the next, the join included", arguments: moveSeeds)
    func noRepeatedPairs(seed: UInt64) {
        let bag = MoveBag(seed: seed, count: moveCount)
        let played = (0..<(moveCount * 100)).map { bag.move(at: $0) }
        for index in 1..<99 {
            let earlier = adjacentPairs(played[max(0, (index - 1) * moveCount - 1)..<(index * moveCount)])
            let current = adjacentPairs(played[(index * moveCount - 1)..<((index + 1) * moveCount)])
            #expect(earlier.isDisjoint(with: current), "pair repeats between bag \(index - 1) and \(index)")
        }
    }

    @Test("the rules hold for many seeds")
    func manySeeds() {
        for seed in UInt64(1)...300 {
            let bag = MoveBag(seed: seed, count: moveCount)
            let played = (0..<(moveCount * 20)).map { bag.move(at: $0) }
            #expect(zip(played, played.dropFirst()).allSatisfy { $0 != $1 }, "seed \(seed) repeats a move")
            for index in 1..<19 {
                let earlier = adjacentPairs(played[max(0, (index - 1) * moveCount - 1)..<(index * moveCount)])
                let current = adjacentPairs(played[(index * moveCount - 1)..<((index + 1) * moveCount)])
                #expect(earlier.isDisjoint(with: current), "seed \(seed) repeats a pair at bag \(index)")
            }
        }
    }

    @Test("the order is fixed by the seed and differs between seeds")
    func seeded() {
        let first = MoveBag(seed: 7, count: moveCount)
        let again = MoveBag(seed: 7, count: moveCount)
        let other = MoveBag(seed: 8, count: moveCount)
        #expect((0..<10).allSatisfy { first.bag($0) == again.bag($0) })
        #expect((0..<10).contains { first.bag($0) != other.bag($0) })
    }

    @Test("a late bag does not depend on how it is reached")
    func randomAccess() {
        let direct = MoveBag(seed: 99, count: moveCount).bag(200)
        let walker = MoveBag(seed: 99, count: moveCount)
        for index in 0...200 { _ = walker.bag(index) }
        #expect(walker.bag(200) == direct)
    }
}

@Suite("Loading performance")
struct LoadingPerformanceTests {
    private let seed: UInt64 = 434

    @Test("it starts on the neutral pose")
    func startsNeutral() {
        #expect(isFacing(LoadingPerformance(seed: seed).pose(at: 0)))
    }

    @Test("every join between moves is the neutral pose, so nothing snaps")
    func seamlessJoins() {
        let performance = LoadingPerformance(seed: seed)
        var time = 0.0
        for position in 0..<(moveCount * 3) {
            time += moves[performance.order.move(at: position)].duration
            #expect(isFacing(performance.pose(at: time - 1e-7), tolerance: 1e-3), "before join \(position)")
            #expect(isFacing(performance.pose(at: time), tolerance: 1e-3), "at join \(position)")
        }
    }

    @Test("a whole bag lasts the same time whatever the order")
    func cycle() {
        let order = LoadingPerformance(seed: seed).order
        for index in [0, 1, 7, 40] {
            let length = order.bag(index).reduce(0) { $0 + moves[$1].duration }
            #expect(abs(length - LoadingMoves.cycleDuration) < 1e-9)
        }
    }

    @Test("the seed changes the performance")
    func seedChangesIt() {
        let a = LoadingPerformance(seed: 1)
        let b = LoadingPerformance(seed: 2)
        #expect(samples(0...120, step: 0.1).contains { a.pose(at: $0) != b.pose(at: $0) })
    }

    @Test("working plays the chained moves")
    func workingChains() {
        let performance = LoadingPerformance(seed: seed)
        for t in samples(0...90, step: 0.37) {
            let shown = AvatarMotion.pose(.work, at: t, seed: seed).with { $0.dots = .zero }
            #expect(shown == performance.pose(at: t))
        }
    }

    @Test("Reduce Motion never chains: no seed moves anything, it only pulses")
    func reduceMotionCalm() {
        for t in samples(0...30, step: 0.25) {
            let a = AvatarMotion.pose(.work, at: t, reduceMotion: true, seed: 1)
            let b = AvatarMotion.pose(.work, at: t, reduceMotion: true, seed: 2)
            #expect(a == b)
            for key in AvatarPose.geometry {
                #expect(a[keyPath: key] == AvatarPose.rest[keyPath: key])
            }
            #expect(a.eyeDot == 0 && a.eyeHappy == 0 && a.eyeOpen == 1)
            #expect((0.59...1.0).contains(a.opacity))
        }
    }
}

@Suite("Per-eye scale")
struct PerEyeScaleTests {
    private let avatar = solid("blobatar:k7q2m9x0:round")

    private func resolved(left: Double, right: Double) -> SolidPose {
        let source = AvatarPose.facing.with { $0.eyeScaleL = left; $0.eyeScaleR = right }
        return SolidPose.resolve(pose: source, look: .zero, restTilt: avatar.restTilt, reduceMotion: false)
    }

    @Test("the solid pose carries each eye's own scale")
    func carries() {
        let pose = resolved(left: 1.5, right: 0.5)
        #expect(pose.eyeScaleL == 1.5 && pose.eyeScaleR == 0.5)
    }

    @Test("the eye cache tells apart poses that differ only in which eye is bigger")
    func cacheKey() {
        let a = SolidEyeKey(geometry: avatar.geometry, pose: resolved(left: 1.5, right: 0.5))
        let b = SolidEyeKey(geometry: avatar.geometry, pose: resolved(left: 0.5, right: 1.5))
        #expect(a != b)
    }

    @Test("flat eyes scale one at a time")
    func flatEyes() {
        let paths = flatRig("blobatar:k7q2m9x0:round").eyePaths(AvatarPose.facing.with { $0.eyeScaleL = 1.5; $0.eyeScaleR = 0.5 })
        #expect(paths.count == 2)
        #expect(paths[0].boundingRect.height > paths[1].boundingRect.height * 2)
    }
}
