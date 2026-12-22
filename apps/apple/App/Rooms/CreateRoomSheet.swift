import PalDesign
import SwiftUI

struct CreateRoomSheet: View {
    @Bindable var rooms: RoomsModel
    let roster: RosterModel
    let router: AppRouter

    @State private var model = CreateRoomModel()

    private var escapePolicy: EscapePolicy {
        model.isCreating
            ? .blocked(.inFlight)
            : EscapePolicy(blocking: .unsavedInput, when: !model.name.isEmpty || !model.selected.isEmpty)
    }

    var body: some View {
        #if os(macOS)
        MacCreateRoom(model: model, rooms: rooms, roster: roster, create: create, createBot: createBot)
            .palEscapePolicy(escapePolicy)
        #else
        PhoneCreateRoom(model: model, rooms: rooms, roster: roster, create: create, createBot: createBot)
            .palEscapePolicy(escapePolicy)
        #endif
    }

    private func create() {
        Task {
            guard let room = await model.create(in: rooms, roster: roster) else { return }
            rooms.showsCreate = false
            router.openRoom(id: room.roomID)
        }
    }

    private func createBot() {
        rooms.showsCreate = false
        router.present(.createBot)
    }
}

struct CreateRoomStatusLine: View {
    let status: CreateRoomModel.Status
    var alignment: TextAlignment = .center

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Text(status.text)
            .font(.ramp(iOS: .footnote, mac: .subheadline))
            .foregroundStyle(status.isError ? Color(theme.palette.destructive) : PalTokens.textTertiary)
            .multilineTextAlignment(alignment)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(status.isError ? "createRoomFailure" : "createRoomPickNote")
    }
}

#if os(iOS)
private struct PhoneCreateRoom: View {
    @Bindable var model: CreateRoomModel
    let rooms: RoomsModel
    let roster: RosterModel
    let create: () -> Void
    let createBot: () -> Void

    @FocusState private var nameFocused: Bool

    var body: some View {
        SheetChrome(
            title: String(localized: "New Group Chat"),
            surface: .canvas,
            accessibilityIdentifier: "createRoomSheet",
            onLeading: { rooms.showsCreate = false },
            content: {
                ScrollView {
                    CreateRoomBody(model: model, rooms: rooms, roster: roster, layout: .phone, nameFocus: $nameFocused, createBot: createBot)
                        .padding(.horizontal, PalMetrics.screenMargin)
                        .padding(.top, 2)
                        .padding(.bottom, PalMetrics.screenMargin)
                }
                .scrollBounceBehavior(.basedOnSize)
                .scrollDismissesKeyboard(.interactively)
                .sheetBottomAction(keyboardUp: nameFocused) {
                    VStack(spacing: 10) {
                        CreateRoomStatusLine(status: model.status)
                        SheetBottomButton(
                            String(localized: "Create Group"), isBusy: model.isCreating, isEnabled: model.canCreate,
                            accessibilityIdentifier: "roomCreateButton", action: create
                        )
                    }
                }
            }
        )
        .interactiveDismissDisabled(model.isCreating)
    }
}
#endif
