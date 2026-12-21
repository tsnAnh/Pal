import PalBotProfile
import PalConnect
import PalDesign
import PalProtocol
import SwiftUI

struct DiscordConnectedView: View {
    let access: DiscordAccessModel
    let grant: SendGrantModel
    let setup: DiscordSetupModel
    let installed: DiscordInstalled
    let close: () -> Void

    @State private var confirmsDisconnect = false
    @State private var openThread: String?
    @Environment(\.hermesTheme) private var theme

    private static let refreshInterval = Duration.seconds(5)

    private var name: String { setup.displayName }
    private var page: DiscordConnectedPage { DiscordConnectedPage(displayName: name, installed: installed, adapter: access.audience?.adapter) }
    private var scope: ChatInstallScope { ChatInstallScope(provider: "discord", workspace: installed.guildID) }

    var body: some View {
        SetupChrome(title: String(localized: "\(name) in Discord"), accessibilityIdentifier: "discordConnected", close: close) {
            VStack(spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: PalMetrics.screenMargin) {
                        status
                        content
                        sending
                        problem
                        disconnect
                    }
                    .frame(maxWidth: 560, alignment: .leading)
                    .frame(maxWidth: .infinity)
                    .padding(PalMetrics.screenMargin)
                }
                .scrollIndicators(.hidden)
                footer
            }
        }
        .task { await grant.load() }
        .task {
            await access.load(scope: scope)
            while !Task.isCancelled {
                try? await Task.sleep(for: Self.refreshInterval)
                await access.refresh()
            }
        }
        .discordThreadPresentation(item: $openThread) { threadID in
            DiscordThreadDetail(access: access, threadID: threadID, name: name) { openThread = nil }
        }
        .macConfirm(isPresented: $confirmsDisconnect) {
            MacDialogContent(
                String(localized: "Disconnect \(name) from Discord?"),
                message: String(localized: "\(name) stops answering in Discord."),
                actions: [
                    MacDialogAction(String(localized: "Disconnect"), role: .destructive, identifier: "discordDisconnectConfirm") {
                        Task { if await access.disconnect() { await setup.load() } }
                    },
                    MacDialogAction(String(localized: "Cancel"), role: .cancel),
                ]
            )
        }
    }

    private var status: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(page.title)
                .hermesText(.sheetTitle)
                .foregroundStyle(PalTokens.textPrimary)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("discordConnectedTitle")
            Text(page.sentence)
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textTertiary)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("discordConnectedSentence")
            if page.offersReconnect, page.state != .connecting {
                SetupButton(
                    title: String(localized: "Reconnect"), kind: .primary, isBusy: setup.isReconnecting, identifier: "discordConnectedReconnect"
                ) { Task { await setup.reconnect() } }
                .padding(.top, 6)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var content: some View {
        switch access.phase {
        case .loading:
            ProgressView().frame(maxWidth: .infinity, minHeight: 160).accessibilityIdentifier("discordAccessLoading")
        case .failed:
            VStack(spacing: 10) {
                Text("Couldn't load who can talk to \(name)").hermesText(.rowTitle).foregroundStyle(PalTokens.textPrimary)
                Text("Check your connection and try again.").hermesText(.rowSubtitle).foregroundStyle(PalTokens.textTertiary)
                Button { Task { await access.reload() } } label: { Label("Try again", palIcon: "arrow.clockwise") }
                    .glassButtonStyle()
                    .accessibilityIdentifier("discordAccessRetry")
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 24)
            .accessibilityIdentifier("discordAccessFailed")
        case .ready:
            DiscordPendingSection(access: access, name: name)
            ForEach(DiscordAccessKind.allCases, id: \.self) { DiscordIDSection(access: access, kind: $0, name: name) }
            mention
            if access.listsThreads {
                DiscordThreadsSection(access: access, name: name) { openThread = $0 }
            }
        }
    }

    private var mention: some View {
        SlackGroup(
            caption: String(localized: "In channels"),
            footer: String(localized: "When this is on, \(name) answers in a channel only when someone @mentions it."),
            identifier: "discordMention"
        ) {
            SettingsRow.toggle(
                String(localized: "Answer only when mentioned"),
                isOn: Binding(
                    get: { access.audience?.requireMention ?? true },
                    set: { value in Task { await access.setRequireMention(value) } }
                ),
                accessibilityIdentifier: "discordRequireMention"
            )
        }
        .disabled(access.audience == nil || access.isSaving)
    }

    @ViewBuilder
    private var sending: some View {
        if grant.isVisible {
            SlackGroup(caption: String(localized: "Sending"), footer: nil, identifier: "discordSending") {
                SendGrantRow(model: grant)
            }
        }
    }

    private var problem: some View {
        DiscordProblemNotice(access: access, name: name, identifier: "discordProblem")
    }

    private var disconnect: some View {
        SlackGroup(caption: String(localized: "Connection"), footer: nil, identifier: "discordDisconnectSection") {
            Button { confirmsDisconnect = true } label: {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Disconnect").hermesText(.rowTitle).fontWeight(.semibold).foregroundStyle(Color(theme.palette.destructive))
                        Text("Removes \(name) from this server").hermesText(.rowSubtitle).foregroundStyle(PalTokens.textTertiary)
                    }
                    Spacer(minLength: 0)
                }
                .padding(PalMetrics.screenMargin)
                .frame(minHeight: PalMetrics.rowMinimumHeight)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(access.isSaving || setup.isReconnecting)
            .accessibilityIdentifier("discordDisconnect")
        }
    }

    private var footer: some View {
        HStack {
            Spacer(minLength: 0)
            SetupButton(title: String(localized: "Done"), kind: .primary, identifier: "discordConnectedDone", action: close)
                .keyboardShortcut(.defaultAction)
        }
        .setupFooter(fillsWidth: false)
    }
}
