import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct SlackMessagingSettings: View {
    let members: ChatMembersModel
    let grant: SendGrantModel
    let name: String
    let workspace: String

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.screenMargin) {
            audience
            if grant.isVisible {
                SlackGroup(caption: String(localized: "Sending"), footer: nil, identifier: "slackSending") {
                    SendGrantRow(model: grant)
                }
            }
            notice
        }
        .task {
            await grant.load()
            await members.load(scope: grant.connection?.scope ?? ChatInstallScope(provider: "slack", workspace: ""))
        }
    }

    @ViewBuilder
    private var audience: some View {
        switch members.phase {
        case .loading:
            ProgressView().frame(maxWidth: .infinity, minHeight: 160).accessibilityIdentifier("slackPreferencesLoading")
        case .failed:
            VStack(spacing: 10) {
                Text("Couldn't load who can talk to \(name)").hermesText(.rowTitle).foregroundStyle(PalTokens.textPrimary)
                Text("Check your connection and try again.").hermesText(.rowSubtitle).foregroundStyle(PalTokens.textTertiary)
                Button { Task { await members.reload() } } label: { Label("Try again", palIcon: "arrow.clockwise") }
                    .glassButtonStyle()
                    .accessibilityIdentifier("slackPreferencesRetry")
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 24)
            .accessibilityIdentifier("slackPreferencesFailed")
        case .ready:
            SlackAudienceSection(members: members, name: name, workspace: workspace)
        }
    }

    @ViewBuilder
    private var notice: some View {
        if let notice = members.notice {
            SlackNotice(text: Self.copy(for: notice), identifier: "slackMemberNotice")
        }
    }

    private static func copy(for notice: ChatMembersModel.Notice) -> String {
        switch notice {
        case .changedElsewhere: String(localized: "This changed on another device, so Pal reloaded it. Check the choice and try again.")
        case .offline: String(localized: "Couldn't reach Pal. Check your connection and try again.")
        case .notJoined: String(localized: "That channel isn't one it's in anymore. Pick another.")
        case .notSaved: String(localized: "That didn't go through. Try again.")
        }
    }
}
