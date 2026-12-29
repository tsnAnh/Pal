import PalDesign
import SwiftUI

struct AppsScreen: View {
    let profile: String?
    var focus: String?
    var setup: AppsSetupRequest?
    var close: (() -> Void)?

    @Environment(AppsDependencies.self) private var dependencies
    @State private var chosen: String?
    @State private var switched = false

    init(profile: String?, focus: String? = nil, setup: AppsSetupRequest? = nil, close: (() -> Void)? = nil) {
        self.profile = profile
        self.focus = focus
        self.setup = setup
        self.close = close
        _chosen = State(initialValue: profile)
    }

    var body: some View {
        let current = chosen
        let roster = dependencies.roster
        ModelHost {
            ConnectAppsModel(
                connection: dependencies.connection,
                pool: dependencies.hostPool,
                profile: current,
                botName: roster.displayName(forProfile: current),
                browser: WebAuthenticationBrowser(),
                bots: roster.customConnectorBots,
                currentBot: roster.currentBotName(forProfile: current)
            )
        } content: { model in
            ConnectAppsScreen(model: model, focus: switched ? nil : focus, setup: switched ? nil : setup, close: close) { margin in
                if switcherBots.count > 1 {
                    AppsBotSwitcher(bots: switcherBots, selected: roster.currentBotName(forProfile: current), leadingMargin: margin) { bot in
                        switched = true
                        chosen = bot.isDefault ? nil : bot.name
                    }
                }
            }
        }
        .id(current ?? "")
        .onChange(of: profile) { _, next in
            switched = false
            chosen = next
        }
    }

    private var switcherBots: [BotRow] {
        let roster = dependencies.roster
        let selected = roster.currentBotName(forProfile: chosen)
        let listed = roster.bots.filter { !$0.isHidden || $0.name == selected }
        return listed.filter(\.isPinned) + listed.filter { !$0.isPinned && $0.isPrimary } + listed.filter { !$0.isPinned && !$0.isPrimary }
    }
}
