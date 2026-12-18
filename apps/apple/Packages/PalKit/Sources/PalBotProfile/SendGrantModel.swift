import Foundation
import Observation
import PalProtocol

@MainActor
@Observable
public final class SendGrantModel {
    public enum Phase: Equatable, Sendable {
        case loading
        case ready
        case writing
        case unsupported
        case failed
    }

    public enum WriteFailure: Equatable, Sendable {
        case offline
        case notSaved
    }

    public private(set) var phase = Phase.loading
    public private(set) var isOn = false
    public private(set) var writeFailure: WriteFailure?
    public private(set) var connection: ChatConnectionWire?

    private let provider: MessagingProvider
    private let client: any ChatConnectionClient

    public init(provider: MessagingProvider, client: any ChatConnectionClient) {
        self.provider = provider
        self.client = client
    }

    public var isDisabled: Bool { phase != .ready }
    public var isVisible: Bool { phase != .unsupported }

    public func load() async {
        guard phase != .writing else { return }
        do {
            let connections = try await client.connections()
            guard let own = connections.first(where: { $0.providerId == provider.rawValue }) else {
                phase = .failed
                return
            }
            connection = own
            isOn = own.sendGrant
            phase = .ready
        } catch is CancellationError {
        } catch ChatInstallClientError.unsupported {
            phase = .unsupported
        } catch {
            if phase == .loading { phase = .failed }
        }
    }

    public func set(_ enabled: Bool) async {
        guard phase == .ready, enabled != isOn else { return }
        let previous = isOn
        isOn = enabled
        phase = .writing
        writeFailure = nil
        do {
            isOn = try await client.setSendGrant(provider: provider.rawValue, enabled: enabled)
        } catch is CancellationError {
            isOn = previous
        } catch {
            isOn = previous
            writeFailure = ChatInstallClientError(error).isUnreachable ? .offline : .notSaved
        }
        phase = .ready
    }
}
