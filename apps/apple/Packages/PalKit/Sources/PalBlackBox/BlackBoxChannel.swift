import Foundation

public protocol BlackBoxRecording: Sendable {
    var limits: BlackBoxLimits { get }
    func record(_ make: @autoclosure () -> BlackBoxEvent)
}

extension BlackBox: BlackBoxRecording {}

public struct BlackBoxChannel: BlackBoxRecording {
    let box: BlackBox
    let scope: String

    public var limits: BlackBoxLimits { box.limits }

    public func record(_ make: @autoclosure () -> BlackBoxEvent) {
        box.record(make(), scope: scope)
    }
}
