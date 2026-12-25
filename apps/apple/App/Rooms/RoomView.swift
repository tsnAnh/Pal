import PalBotProfile
import PalChat
import PalDesign
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

struct RoomView: View {
    @State private var model: RoomModel
    @State private var draft = ""
    @State private var dictation = DictationController()
    @State private var scrollPosition = ScrollPosition(edge: .bottom)
    @State private var showsDetails = false
    @State private var detailsZoom = false
    @State private var exported: RoomExportedFile?
    @FocusState private var composerFocused: Bool

    let roster: RosterModel
    let router: AppRouter

    @Environment(\.hermesTheme) private var theme
    #if os(macOS)
    @Environment(\.macWindowControlsInset) private var leadingInset
    #endif

    init(model: RoomModel, roster: RosterModel, router: AppRouter) {
        _model = State(initialValue: model)
        self.roster = roster
        self.router = router
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(model.events) { event in
                    RoomEventRow(
                        event: event, room: model.room, roster: roster, canDownload: model.canDownload
                    ) { attachment, event in download(attachment, event) }
                    .id(event.seq)
                }
                ForEach(model.pendingActions) { action in
                    RoomActionCard(
                        action: action, room: model.room, isBusy: model.busyActions.contains(action.id),
                        retry: { model.retry(action) },
                        discard: { model.discard(action) }
                    )
                    .padding(.top, 10)
                }
                workingLine
                if model.isUnreachable { ChatStatusLine(text: String(localized: "Reconnecting…"), symbol: "wifi.slash").padding(.top, 12) }
            }
            .padding(.horizontal, ChatMetrics.edgeMargin)
            .padding(.top, 8)
            .chatColumn()
        }
        .scrollPosition($scrollPosition)
        .reportMasked(.transcript)
        .defaultScrollAnchor(.bottom)
        .defaultScrollAnchor(.bottom, for: .sizeChanges)
        .scrollDismissesKeyboard(.interactively)
        .palFloatingBottomBar { bottomBar.chatColumn() }
        #if os(macOS)
        .palSafeAreaBar(edge: .top) { header }
        .background(PalTokens.content)
        #else
        .palScreenBackground(Color(theme.palette.canvas))
        .palPrincipalToolbarItem { titleCapsule }
        .toolbar {
            ToolbarItem(placement: .trailingBar) { trailingButton }
        }
        .toolbarTitleDisplayMode(.inline)
        #endif
        .attachmentIntake(botName: model.room.name, accent: nil, intake: attach)
        .accessibilityIdentifier("roomScreen")
        .task { await model.run() }
        .onDisappear { dictation.stop() }
        .onChange(of: model.pendingDraft, initial: true) { _, pending in
            guard let pending else { return }
            draft = pending
            model.clearPendingDraft()
            composerFocused = true
        }
        .macSheet(isPresented: $showsDetails, size: .form) {
            RoomDetailsSheet(model: model, roster: roster)
                .zoomDestination(detailsZoom ? .roomDetails(id: model.room.roomID) : nil)
        }
        .fileExporter(isPresented: exportBinding, document: exported?.document, contentType: .data, defaultFilename: exported?.name) { _ in
            exported = nil
        }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.dismissFailure() } })) {
            MacDialogContent(String(localized: "Something went wrong"), message: model.failure ?? "", actions: [
                MacDialogAction("OK", role: .cancel)
            ])
        }
    }

    private var sink: AttachmentSink {
        AttachmentSink(
            photo: { model.attach($0, mime: "image/jpeg") },
            file: { model.attach($0, mime: $1) },
            fail: { model.reportAttachmentFailure($0) }
        )
    }

    private var attach: IntakeHandler {
        { batch in Task { await AttachmentStager.stage(batch, into: sink) } }
    }

    private var exportBinding: Binding<Bool> {
        Binding(get: { exported != nil }, set: { if !$0 { exported = nil } })
    }

    @ViewBuilder
    private var workingLine: some View {
        let names = model.room.members.filter { model.busyMemberIDs().contains($0.memberID) }.map(\.displayName)
        if !names.isEmpty {
            ChatWorkingRow(status: String(localized: "\(FormattedLabel.list(names)) working"), ink: BubblePalette.ink(accent: nil))
                .padding(.top, 12)
        } else if model.isBusy {
            ChatWorkingRow(status: nil, ink: BubblePalette.ink(accent: nil)).padding(.top, 12)
        }
    }

    private var bottomBar: some View {
        VStack(spacing: 0) {
            RoomMemberStrip(room: model.room, roster: roster, busy: model.busyMemberIDs()) { member in
                draft += (draft.isEmpty || draft.hasSuffix(" ") ? "" : " ") + "@\(member.handle) "
                composerFocused = true
            }
            .padding(.top, 6)
            ChatComposer(
                botName: model.room.name,
                accent: nil,
                answersQuestion: false,
                attachments: model.pendingAttachments,
                slashItems: nil,
                refreshSlashItems: {},
                fileRefResult: nil,
                loadFileRefs: { _ in },
                replyTarget: nil,
                cancelReply: {},
                canSend: model.canSend,
                dictation: dictation,
                draft: $draft,
                focused: $composerFocused,
                send: { text in
                    dictation.stop()
                    model.send(text)
                    draft = ""
                },
                openVoiceMode: nil,
                removeAttachment: { model.removeUpload($0) },
                attachPhotos: { items in Task { await AttachmentStager.stage(photos: items, into: sink) } },
                attachCapture: { image in Task { await AttachmentStager.stage(image: image, into: sink) } },
                attach: attach,
                prompt: Self.composerPrompt
            )
        }
    }

    private static var composerPrompt: String {
        #if os(macOS)
        String(localized: "Message the group, @ to ask one bot")
        #else
        String(localized: "Message the group")
        #endif
    }

    private var stopButton: some View {
        Button { model.stop() } label: {
            PalIcon("stop.fill")
        }
        .disabled(!model.canStop)
        .accessibilityLabel(Text("Stop"))
        .accessibilityIdentifier("roomStopButton")
    }

    private func open(details zooms: Bool) {
        detailsZoom = zooms
        showsDetails = true
    }

    private var titleCapsule: some View {
        Button { open(details: true) } label: { titleLabel }
            .buttonStyle(.plain)
            .zoomSource(.roomDetails(id: model.room.roomID))
            .accessibilityLabel(Text(model.room.name))
            .accessibilityHint(Text("Shows details for this group chat"))
            .accessibilityIdentifier("roomTitle")
    }

    #if os(macOS)
    private var titleLabel: some View {
        HStack(spacing: 8) {
            RoomMemberCluster(room: model.room, roster: roster, size: MacRoomMetrics.headerBlob, overlap: MacRoomMetrics.headerOverlap, limit: 3)
            VStack(alignment: .leading, spacing: 0) {
                Text(model.room.name)
                    .font(.headline)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Text(memberLine(model.room))
                    .font(.subheadline)
                    .foregroundStyle(PalTokens.textSecondary)
                    .lineLimit(1)
            }
        }
        .contentShape(Rectangle())
    }

    private var header: some View {
        HStack(spacing: 12) {
            titleCapsule
            Spacer(minLength: 0)
            if model.canStop {
                stopButton
                    .buttonStyle(.plain)
                    .foregroundStyle(PalTokens.textPrimary)
                    .frame(width: 33, height: 33)
                    .palGlass(Circle())
                    .contentShape(Circle())
            }
        }
        .padding(.leading, 20 + leadingInset)
        .padding(.trailing, 12)
        .frame(minHeight: MacMetrics.topBarHeight)
        .background(PalTokens.content)
    }
    #else
    private var titleLabel: some View {
        HStack(spacing: 8) {
            RoomMemberCluster(room: model.room, roster: roster, size: 24, overlap: 8, limit: 3)
            Text(model.room.name).hermesText(.botName).lineLimit(1)
        }
        .foregroundStyle(Color(theme.palette.textPrimary))
        .padding(.leading, 8)
        .padding(.trailing, 14)
        .frame(minHeight: ChatMetrics.headerButtonDiameter)
        .palGlass(Capsule(), interactive: false)
    }

    @ViewBuilder
    private var trailingButton: some View {
        if model.canStop {
            stopButton
        } else {
            Button { open(details: false) } label: { PalIcon("ellipsis") }
                .accessibilityLabel(Text("Group chat details"))
                .accessibilityIdentifier("roomMoreButton")
        }
    }
    #endif

    private func download(_ attachment: RoomAttachment, _ event: RoomEvent) {
        Task {
            guard let data = await model.download(attachment, in: event) else { return }
            exported = RoomExportedFile(name: attachment.name, document: RoomFileDocument(data: data))
        }
    }
}

struct RoomFileDocument: FileDocument {
    static let readableContentTypes: [UTType] = [.data]
    let data: Data

    init(data: Data) {
        self.data = data
    }

    init(configuration: ReadConfiguration) throws {
        data = configuration.file.regularFileContents ?? Data()
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: data)
    }
}

struct RoomExportedFile {
    let name: String
    let document: RoomFileDocument
}
