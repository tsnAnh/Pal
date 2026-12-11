import PalBotProfile
import PalConnect
import PalDesign
import SwiftUI

struct DiscordEntryView: View {
    let botName: String
    let displayName: String
    let spec: BotAvatarSpec?
    let services: BotsServices
    let source: ChatInstallSource

    @Environment(\.dismiss) private var dismiss

    private func makeModel() -> DiscordSetupModel {
        let arguments = ProcessInfo.processInfo.arguments
        guard arguments.contains(ScriptedDiscordSetup.argument) else {
            return DiscordSetupModel(
                displayName: displayName,
                gateway: DiscordSetupLiveGateway(service: services.ownerConnectService(), client: source.client, spec: spec)
            )
        }
        return DiscordSetupModel(
            displayName: displayName,
            gateway: ScriptedDiscordSetup(
                appReady: arguments.contains(ScriptedDiscordSetup.appReadyArgument),
                needsOwner: arguments.contains(ScriptedDiscordSetup.needsOwnerArgument),
                offline: arguments.contains(ScriptedDiscordSetup.offlineArgument),
                connected: arguments.contains(ScriptedDiscordSetup.connectedArgument), channel: botName
            ),
            timing: ScriptedDiscordSetup.timing
        )
    }

    var body: some View {
        ModelHost {
            makeModel()
        } content: { model in
            DiscordSetupScreen(model: model, source: source, close: { dismiss() })
                .onChange(of: model.stage) { _, _ in MessagingChange.post(botName: botName) }
        }
        .environment(\.sheetChromeHostedInNavigation, true)
        .onDisappear { MessagingChange.post(botName: botName) }
    }
}

struct DiscordSetupScreen: View {
    @State private var model: DiscordSetupModel
    let source: ChatInstallSource
    let close: () -> Void

    init(model: DiscordSetupModel, source: ChatInstallSource, close: @escaping () -> Void) {
        _model = State(initialValue: model)
        self.source = source
        self.close = close
    }

    private var title: String { String(localized: "Add \(model.displayName) to Discord") }

    var body: some View {
        content
            .background(PalTokens.content)
            .task { await model.load() }
            #if os(macOS)
            .navigationBarBackButtonHidden(true)
            #endif
    }

    @ViewBuilder
    private var content: some View {
        switch model.stage {
        case .loading:
            DelayedReveal { ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity).accessibilityIdentifier("discordSetupLoading") }
        case .flow:
            StepFlowView(model: model.flow, title: title, close: close) { step in accessory(step) }
        case .connected(let installed):
            ModelHost {
                DiscordAccessModel(client: source.members, installs: source.client)
            } content: { access in
                ModelHost {
                    SendGrantModel(provider: .discord, client: source.connections)
                } content: { grant in
                    DiscordConnectedView(access: access, grant: grant, setup: model, installed: installed, close: close)
                }
            }
        case .status(let status):
            statusPage(status, identifierPrefix: "discordSetupStatus") { Task { await model.load() } }
        case .notConnected(let status):
            statusPage(status, identifierPrefix: "discordOffline", isBusy: model.isReconnecting) { Task { await model.reconnect() } }
        }
    }

    private func statusPage(
        _ status: SetupStatus, identifierPrefix: String, isBusy: Bool = false, perform: @escaping () -> Void
    ) -> some View {
        SetupChrome(title: title, accessibilityIdentifier: "discordSetupFrame", close: close) {
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                StatusBlock(status: status, isBusy: isBusy, identifierPrefix: identifierPrefix, perform: perform)
                Spacer(minLength: 0)
            }
        }
    }

    @ViewBuilder
    private func accessory(_ step: FlowStep) -> some View {
        if step.id == DiscordSetupPlan.doneID, let url = model.installed.flatMap(DiscordSetupPlan.channelURL) {
            SetupButton(title: String(localized: "Open in Discord"), identifier: "discordOpen") { ExternalLink.open(url) }
        }
    }
}
