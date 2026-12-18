import Foundation
import Observation
import PalProtocol

@MainActor
@Observable
public final class CodemodeModel {
    public enum Phase: Equatable, Sendable {
        case hidden
        case ready(SettingsWire.Codemode)
        case saving(SettingsWire.Codemode)
    }

    public private(set) var phase: Phase = .hidden
    public private(set) var changeFailed = false

    public init() {}

    public var isOn: Bool {
        switch phase {
        case .hidden: false
        case .ready(let status), .saving(let status): status.enabled
        }
    }

    public var isAvailable: Bool {
        if case .ready(let status) = phase { return status.available }
        return false
    }

    public func load(api: SettingsAPI) async {
        if case .saving = phase { return }
        do {
            phase = .ready(try await api.codemodeStatus())
        } catch is CancellationError {
            return
        } catch SettingsFailure.unsupported {
            phase = .hidden
        } catch {
            return
        }
    }

    public func set(_ enabled: Bool, api: SettingsAPI) async {
        guard case .ready(let previous) = phase, previous.enabled != enabled, previous.available || !enabled else { return }
        changeFailed = false
        phase = .saving(SettingsWire.Codemode(enabled: enabled, available: previous.available))
        do {
            phase = .ready(try await api.setCodemode(enabled))
        } catch is CancellationError {
            phase = .ready(previous)
        } catch SettingsFailure.unsupported {
            phase = .hidden
        } catch {
            phase = .ready(previous)
            changeFailed = true
        }
    }
}
