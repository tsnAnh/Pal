import PalChat
import SwiftUI

struct ViewerComposerBar: View {
    let model: ChatModel
    let attach: ComposerAttachActions
    let title: String
    @Binding var composer: ViewerComposerState
    let dictation: DictationController
    var focused: FocusState<Bool>.Binding
    let removeAttachment: (UUID) -> Void
    let submit: () -> Void

    var body: some View {
        ChatComposer(
            botName: model.bot.displayName,
            accent: model.chatAccent,
            answersQuestion: false,
            attachments: model.attachments,
            slashItems: model.slashItems,
            refreshSlashItems: { model.refreshSlashItems() },
            fileRefResult: model.fileRefResult,
            loadFileRefs: { model.loadFileRefs(word: $0) },
            replyTarget: nil,
            cancelReply: {},
            canSend: model.canSendAttachments,
            dictation: dictation,
            draft: $composer.draft,
            focused: focused,
            send: { _, _ in submit() },
            openVoiceMode: nil,
            removeAttachment: removeAttachment,
            attachPhotos: attach.photos,
            attachCapture: attach.capture,
            attach: attach.intake,
            prompt: composer.placeholder(title: title),
            clearGlass: PlatformVariant.pick(mac: true, iOS: false)
        )
        .frame(maxWidth: 680)
    }
}
