import PalDesign
import SwiftUI

struct SlackLinkView: View {
    @State private var model: SlackModel
    let source: ChatInstallSource
    let closeSheet: (() -> Void)?
    let close: () -> Void
    let linked: () -> Void
    let disconnected: () -> Void

    init(
        model: SlackModel, source: ChatInstallSource, closeSheet: (() -> Void)?, close: @escaping () -> Void, linked: @escaping () -> Void,
        disconnected: @escaping () -> Void
    ) {
        _model = State(initialValue: model)
        self.source = source
        self.closeSheet = closeSheet
        self.close = close
        self.linked = linked
        self.disconnected = disconnected
    }

    var body: some View {
        content
            .task { await model.load() }
            .onChange(of: model.isLinked) { _, isLinked in
                if isLinked {
                    MessagingChange.post(botName: model.botName)
                    linked()
                }
            }
            .onDisappear { model.stop() }
            .macConfirm(isPresented: $model.confirmsDisconnect) {
                MacDialogContent(
                    String(localized: "Disconnect Slack?"),
                    message: String(localized: "\(model.displayName) stops responding in Slack."),
                    actions: [
                        MacDialogAction(String(localized: "Disconnect"), role: .destructive, identifier: "slackDisconnectConfirm") {
                            Task {
                                guard await model.disconnect() else { return }
                                MessagingChange.post(botName: model.botName)
                                disconnected()
                            }
                        },
                        MacDialogAction(String(localized: "Cancel"), role: .cancel),
                    ]
                )
            }
    }

    @ViewBuilder
    private var content: some View {
        if let page = model.page, !model.isEnteringTokens {
            SlackLinkStatusView(model: model, page: page, source: source, close: close)
        } else if let closeSheet {
            SheetChrome(title: String(localized: "Slack"), accessibilityIdentifier: "slackScreenSheet", onLeading: closeSheet) {
                SlackTokensView(model: model)
            }
        } else {
            SlackTokensView(model: model)
        }
    }
}
