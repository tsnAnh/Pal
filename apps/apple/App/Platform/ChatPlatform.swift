import PalDesign
import PalRoster
import SwiftUI

enum ChatLoading {
    static let delay = Duration.milliseconds(300)
}

extension View {
    func chatListRow() -> some View {
        padding(.horizontal, ChatMetrics.edgeMargin).chatColumn()
    }

    func chatColumn() -> some View {
        #if os(macOS)
        frame(maxWidth: ChatMetrics.readingColumn + 2 * ChatMetrics.edgeMargin).frame(maxWidth: .infinity)
        #else
        frame(maxWidth: ChatMetrics.padColumn + 2 * ChatMetrics.edgeMargin).frame(maxWidth: .infinity)
        #endif
    }

    func macChatChrome(
        model: ChatModel,
        router: AppRouter,
        find: @escaping () -> Void,
        focusComposer: @escaping () -> Void
    ) -> some View {
        #if os(macOS)
        VStack(spacing: 0) {
            ChatMacHeaderHost(model: model, router: router)
            self
        }
        .modifier(MacChatActions(find: find, focusComposer: focusComposer))
        #else
        self
        #endif
    }
}
