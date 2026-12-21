import PalBotProfile
import PalConnect
import PalDesign

struct SlackTarget {
    let botName: String
    let displayName: String
    let spec: BotAvatarSpec?
    let services: BotsServices
    let source: ChatInstallSource
}

extension ConnectBotInstall {
    init(slack: MessagingStatus, botName: String) {
        switch slack {
        case .needsReinstall: self = .needsReinstall(summary: String(localized: "Needs reinstall for a new permission"))
        case .live(let workspace):
            self = .installed(summary: workspace.map { String(localized: "\(botName) is live in \($0)") } ?? String(localized: "\(botName) is live in Slack"))
        case .loading, .notAdded, .unavailable: self = .notInstalled
        }
    }
}

extension ConnectAppsModel {
    var botInstall: ConnectBotInstall { ConnectBotInstall(slack: slackStatus, botName: botName) }

    func loadSlack() async {
        guard let target = slackTarget else { return }
        let loader = ProfileMessaging.loader(botName: target.botName, source: target.source, services: target.services)
        if let loaded = await loader.load() { slackStatus = loaded.slack }
    }

    func openSlack() {
        guard slackTarget != nil else { return }
        showsSlack = true
    }

    func closeSlack() {
        showsSlack = false
    }
}
