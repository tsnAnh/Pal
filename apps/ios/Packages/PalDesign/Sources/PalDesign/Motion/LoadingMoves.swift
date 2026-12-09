import Foundation

enum LoadingMoves {
    static let resourceName = "avatar-move-clips"

    static let all: [LoadingClip] = LoadingClips.parse(bundledData())

    static let cycleDuration: Double = all.reduce(0) { $0 + $1.duration }

    static func bundledData() -> Data {
        guard let url = Bundle.module.url(forResource: resourceName, withExtension: "json") else {
            preconditionFailure("\(resourceName).json is missing from the PalDesign bundle")
        }
        do {
            return try Data(contentsOf: url)
        } catch {
            preconditionFailure("\(resourceName).json is unreadable: \(error)")
        }
    }
}

struct LoadingPerformance: Sendable {
    let order: MoveBag
    private let clips: [LoadingClip]
    private let cycleDuration: Double

    init(seed: UInt64, clips: [LoadingClip] = LoadingMoves.all) {
        self.clips = clips
        cycleDuration = clips.reduce(0) { $0 + $1.duration }
        order = MoveBag(seed: seed, count: clips.count)
    }

    func pose(at t: Double) -> AvatarPose {
        let time = max(t, 0)
        let index = Int((time / cycleDuration).rounded(.down))
        var remaining = time - Double(index) * cycleDuration
        for move in order.bag(index) {
            let clip = clips[move]
            if remaining < clip.duration { return clip.pose(at: remaining) }
            remaining -= clip.duration
        }
        return .facing
    }
}
