#if os(macOS)
import PalBotProfile
import PalDesign
import SwiftUI

struct MacClaudeLoginSection: View {
    let hub: SettingsHub

    @LazyState private var model: ClaudeLoginModel

    init(hub: SettingsHub) {
        self.hub = hub
        _model = LazyState { hub.claudeLoginModel() }
    }

    var body: some View {
        MacSectionPage(destination: .claudeLogin) {
            ClaudeLoginContent(model: model)
        }
    }
}
#endif
