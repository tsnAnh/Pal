import PalBotProfile
import PalConnect
import PalDesign
import PalProtocol
import SwiftUI

extension MessagingProvider {
    var displayName: String {
        switch self {
        case .slack: String(localized: "Slack")
        case .discord: String(localized: "Discord")
        }
    }

    var rowIdentifierName: String {
        switch self {
        case .slack: "Slack"
        case .discord: "Discord"
        }
    }

    func rowTitle(_ status: MessagingStatus) -> String {
        status == .notAdded ? String(localized: "Add to \(displayName)") : displayName
    }
}

enum ProfileMessaging {
    @MainActor
    static func loader(botName: String, source: ChatInstallSource, services: BotsServices) -> MessagingStatusLoader {
        MessagingStatusLoader(client: source.connections) { await legacySlack(botName: botName, source: source, services: services) }
    }

    private static func legacySlack(botName: String, source: ChatInstallSource, services: BotsServices) async -> MessagingStatus? {
        do {
            return try legacyStatus(await source.client.status(ChatInstallScope(provider: "slack", workspace: "")))
        } catch is CancellationError {
            return nil
        } catch ChatInstallClientError.unsupported {
            return (try? await services.slack.status(profile: botName)).map { status in
                switch status.connection {
                case .connected: MessagingStatus.live(name: nil)
                case .failed: .needsReinstall(name: nil)
                case .notConnected, .starting: .notAdded
                }
            } ?? .unavailable
        } catch {
            return .unavailable
        }
    }

    private static func legacyStatus(_ result: ChatInstallStatusResult) -> MessagingStatus {
        guard result.state.step == .ready else { return .notAdded }
        let name = result.installation?.workspaceName
        return result.installation?.status == .needsReauth ? .needsReinstall(name: name) : .live(name: name)
    }
}

struct ProfileMessagingValue: View {
    let provider: MessagingProvider
    let status: MessagingStatus

    private var prefix: String { "profile\(provider.rowIdentifierName)" }

    var body: some View {
        switch status {
        case .notAdded:
            EmptyView()
        case .loading:
            ProgressView().controlSize(.small).accessibilityIdentifier("\(prefix)Loading")
        case .unavailable:
            Text("Couldn't check")
                .foregroundStyle(PalTokens.textTertiary)
                .accessibilityIdentifier("\(prefix)Unavailable")
        case .needsReinstall:
            Label { Text("Needs reinstall") } icon: { PalIcon("exclamationmark.triangle", ink: .secondary) }
                .foregroundStyle(Color.orange)
                .accessibilityIdentifier("\(prefix)NeedsReinstall")
        case .live(let name):
            HStack(spacing: 4) {
                if let name { Text("In \(name)").foregroundStyle(PalTokens.textSecondary).lineLimit(1) }
                if name != nil { Text("·").foregroundStyle(PalTokens.textSecondary) }
                Text("● Live").foregroundStyle(Color.green).fixedSize()
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("\(prefix)Live")
        }
    }
}
