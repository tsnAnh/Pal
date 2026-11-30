import Foundation
import PalProtocol

public struct SlackConnectedPage: Sendable, Equatable {
    public let state: ChatAdapterState
    public let title: String
    public let sentence: String

    public init(displayName: String, state: ChatAdapterState, detail: String?) {
        self.state = state
        let offline = String(localized: "\(displayName) is not connected to Slack")
        switch state {
        case .online:
            title = String(localized: "\(displayName) is in Slack")
            sentence = String(localized: "Connected. You can DM or @mention \(displayName) in Slack.")
        case .connecting:
            title = String(localized: "\(displayName) is connecting to Slack")
            sentence = String(localized: "Slack is still starting. This page updates by itself.")
        case .notStarted:
            title = offline
            sentence = String(localized: "Slack has not started for \(displayName) yet. Reconnect to start it.")
        case .failed, .unknown:
            title = offline
            sentence = detail.flatMap { $0.isEmpty ? nil : $0 }
                ?? String(localized: "Slack didn't start for \(displayName). Reconnect to try again.")
        }
    }

    public var offersReconnect: Bool { state != .online }

    public var problem: SetupStatus? {
        switch state {
        case .online, .connecting: return nil
        case .notStarted, .failed, .unknown:
            var status = SetupStatus(
                title: title, reason: sentence, actionTitle: String(localized: "Reconnect"), code: "slack_\(state.rawValue)"
            )
            status.method = "messaging.slack.status"
            return status
        }
    }
}
