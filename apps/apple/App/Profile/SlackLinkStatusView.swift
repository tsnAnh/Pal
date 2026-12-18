import PalBotProfile
import PalConnect
import PalDesign
import SwiftUI

struct SlackLinkStatusView: View {
    let model: SlackModel
    let page: SlackConnectedPage
    let source: ChatInstallSource
    let close: () -> Void

    @LazyState private var members: ChatMembersModel
    @LazyState private var grant: SendGrantModel
    @Environment(\.hermesTheme) private var theme

    init(model: SlackModel, page: SlackConnectedPage, source: ChatInstallSource, close: @escaping () -> Void) {
        self.model = model
        self.page = page
        self.source = source
        self.close = close
        _members = LazyState { ChatMembersModel(client: source.members) }
        _grant = LazyState { SendGrantModel(provider: .slack, client: source.connections) }
    }

    private var workspace: String { grant.connection?.workspaceName ?? String(localized: "your workspace") }

    var body: some View {
        SetupChrome(title: String(localized: "\(model.displayName) in Slack"), accessibilityIdentifier: "slackConnectedPage", close: close) {
            VStack(spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: PalMetrics.screenMargin) {
                        liveState
                        notice
                        if page.state == .online {
                            SlackMessagingSettings(members: members, grant: grant, name: model.displayName, workspace: workspace)
                        }
                        connection
                    }
                    .frame(maxWidth: 560, alignment: .leading)
                    .frame(maxWidth: .infinity)
                    .padding(PalMetrics.screenMargin)
                }
                .scrollIndicators(.hidden)
                footer
            }
        }
    }

    @ViewBuilder
    private var liveState: some View {
        if let problem = page.problem {
            StatusBlock(status: problem, isBusy: model.isReconnecting, identifierPrefix: "slackOffline", perform: reconnect)
        } else {
            VStack(alignment: .leading, spacing: 6) {
                Text(page.title)
                    .hermesText(.sheetTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("slackConnectedTitle")
                Text(page.sentence)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textTertiary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("slackConnectedSentence")
                if page.state == .online, let name = grant.connection?.workspaceName {
                    Text("In \(name) · ● Live")
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.workingDot))
                        .accessibilityIdentifier("slackConnectedWorkspace")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private var notice: some View {
        if let notice = model.notice {
            SlackNotice(text: notice, identifier: "slackNotice")
        }
    }

    private var connection: some View {
        SlackGroup(caption: String(localized: "Connection"), footer: nil, identifier: "slackConnection") {
            if model.checkFailed {
                SettingsRow.navigate(String(localized: "Retry"), accessibilityIdentifier: "slackRetryButton") {
                    Task { await model.recheck() }
                }
                PalHairline()
            }
            SettingsRow.navigate(String(localized: "Update tokens"), accessibilityIdentifier: "slackUpdateTokensButton") {
                model.beginUpdateTokens()
            }
            .disabled(model.isReconnecting)
            PalHairline()
            Button { model.confirmsDisconnect = true } label: {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Disconnect").hermesText(.rowTitle).fontWeight(.semibold).foregroundStyle(Color(theme.palette.destructive))
                        Text("Removes \(model.displayName) from this workspace")
                            .hermesText(.rowSubtitle)
                            .foregroundStyle(PalTokens.textTertiary)
                    }
                    Spacer(minLength: 0)
                }
                .padding(PalMetrics.screenMargin)
                .frame(minHeight: PalMetrics.rowMinimumHeight)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(model.isReconnecting)
            .accessibilityIdentifier("slackDisconnectButton")
        }
    }

    @ViewBuilder
    private var footer: some View {
        HStack {
            Spacer(minLength: 0)
            if !page.offersReconnect {
                SetupButton(title: String(localized: "Done"), kind: .primary, identifier: "slackDoneButton", action: close)
                    .keyboardShortcut(.defaultAction)
            } else if page.problem == nil {
                SetupButton(
                    title: String(localized: "Reconnect"), kind: .primary, isBusy: model.isReconnecting, identifier: "slackOfflineAction",
                    action: reconnect
                )
            }
        }
        .setupFooter(fillsWidth: false)
    }

    private func reconnect() {
        Task { await model.reconnect() }
    }
}
