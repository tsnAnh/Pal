import Foundation
import PalProtocol

public struct DiscordConnectedPage: Sendable, Equatable {
    public let state: ChatAdapterState
    public let title: String
    public let sentence: String
    public let problem: SetupStatus?

    public init(displayName: String, installed: DiscordInstalled, adapter: ChatAdapterStatusWire?) {
        var live = installed
        live.adapter = adapter ?? installed.adapter
        state = live.adapter?.state ?? .unknown
        switch state {
        case .online:
            let channel = installed.channelName.map { "#\($0)" } ?? String(localized: "its channel")
            title = String(localized: "\(displayName) is in Discord")
            sentence = String(localized: "Connected. \(displayName) answers in \(channel) in \(installed.guildName).")
            problem = nil
        case .connecting:
            title = String(localized: "\(displayName) is connecting to Discord")
            sentence = String(localized: "Discord is still starting. This page updates by itself.")
            problem = nil
        case .notStarted, .failed, .unknown:
            let status = DiscordSetupPlan.notConnected(live)
            title = String(localized: "\(displayName) is not connected to Discord")
            sentence = status?.reason ?? String(localized: "Discord didn't start for \(displayName). Reconnect to try again.")
            problem = status
        }
    }

    public var offersReconnect: Bool { state != .online }
}
