import PalBotProfile
import PalConnect
import PalDesign
import SwiftUI

private enum SlackRoute: Equatable {
    case checking
    case unreachable
    case connected
    case setup
}

struct SlackEntryView: View {
    let botName: String
    let displayName: String
    let spec: BotAvatarSpec?
    let services: BotsServices
    let source: ChatInstallSource
    var closeSheet: (() -> Void)?

    @State private var route = SlackRoute.checking
    @State private var visit = 0
    @Environment(\.dismiss) private var dismiss

    private var close: () -> Void { closeSheet ?? { dismiss() } }

    var body: some View {
        Group {
            switch route {
            case .checking:
                DelayedReveal { ProgressView() }
            case .unreachable:
                SetupChrome(title: String(localized: "Slack"), accessibilityIdentifier: "slackUnreachable", close: close) {
                    StatusBlock(status: SetupStatus(code: SetupStatusClass.offline.rawValue), identifierPrefix: "slackUnreachableStatus") {
                        route = .checking
                    }
                }
            case .connected:
                tokenLink {}
            case .setup:
                ModelHost {
                    SlackSetupModel(botName: botName, displayName: displayName, spec: spec, client: source.client, members: source.members)
                } content: {
                    SlackSetupScreen(model: $0, spec: spec, events: source.events, close: close) { leave in
                        tokenLink {
                            leave()
                            show(.connected)
                        }
                    }
                }
                .id(visit)
            }
        }
        .environment(\.sheetChromeHostedInNavigation, closeSheet == nil)
        .task(id: route) { await check() }
        .onDisappear { MessagingChange.post(botName: botName) }
    }

    private func check() async {
        guard route == .checking else { return }
        do {
            let status = try await services.slack.status(profile: botName)
            route = status.connection == .notConnected ? .setup : .connected
        } catch is CancellationError {
        } catch {
            route = .unreachable
        }
    }

    private func show(_ next: SlackRoute) {
        visit += 1
        route = next
    }

    private func tokenLink(linked: @escaping () -> Void) -> some View {
        ModelHost {
            SlackModel(botName: botName, displayName: displayName, services: services, installs: source.client)
        } content: {
            SlackLinkView(model: $0, source: source, closeSheet: closeSheet, close: close, linked: linked) { show(.setup) }
        }
        .id(visit)
    }
}
