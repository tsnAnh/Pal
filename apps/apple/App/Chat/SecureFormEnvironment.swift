import SwiftUI

private struct OpenBotComputerKey: EnvironmentKey {
    static let defaultValue: @MainActor (String) -> Bool = { _ in false }
}

extension EnvironmentValues {
    var openBotComputer: @MainActor (String) -> Bool {
        get { self[OpenBotComputerKey.self] }
        set { self[OpenBotComputerKey.self] = newValue }
    }
}
