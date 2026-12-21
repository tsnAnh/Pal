import SwiftUI

struct CodemodeScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    var body: some View {
        SettingsPage(title: CodemodeCopy.title, identifier: "codemodeScreen", back: back) {
            SettingsCard(identifier: "codemodeCard") {
                CodemodeRow(model: hub.codemode, api: hub.api)
            }
            CodemodeFailureFootnote(model: hub.codemode)
        }
        .task { await hub.codemode.load(api: hub.api) }
    }
}
