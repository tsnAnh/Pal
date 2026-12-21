#if os(macOS)
import PalDesign
import SwiftUI

struct MacCreateRoom: View {
    @Bindable var model: CreateRoomModel
    let rooms: RoomsModel
    let roster: RosterModel
    let create: () -> Void
    let createBot: () -> Void

    @FocusState private var nameFocused: Bool

    var body: some View {
        ViewThatFits(in: .vertical) {
            panel(scrolls: false)
            panel(scrolls: true)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("createRoomSheet")
    }

    private func panel(scrolls: Bool) -> some View {
        MacBotFormPanel(
            title: "New Group Chat", scrolls: scrolls,
            close: MacBotFormClose(identifier: "createRoomSheet-close", isEnabled: !model.isCreating) { rooms.showsCreate = false }
        ) {
            CreateRoomBody(model: model, rooms: rooms, roster: roster, layout: .mac, nameFocus: $nameFocused, createBot: createBot)
                .padding(.bottom, 20)
        } footer: {
            HStack(spacing: 12) {
                CreateRoomStatusLine(status: model.status, alignment: .leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .layoutPriority(1)
                MacModalActions(
                    isBusy: model.isCreating,
                    canConfirm: model.canCreate,
                    confirmTitle: "Create Group",
                    busyTitle: "Creating…",
                    cancelIdentifier: "roomCancelButton",
                    confirmIdentifier: "roomCreateButton",
                    onCancel: { rooms.showsCreate = false },
                    onConfirm: create
                )
                .fixedSize()
            }
        }
    }
}
#endif
