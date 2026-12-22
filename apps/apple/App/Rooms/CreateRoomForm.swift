import PalBotProfile
import PalDesign
import PalRoster
import SwiftUI

enum CreateRoomLayout {
    case phone
    case mac

    var columns: Int { self == .phone ? 3 : 5 }
    var tileHeight: CGFloat { self == .phone ? 112 : 104 }
    var tileAvatar: CGFloat { self == .phone ? 50 : 46 }
    var fieldHeight: CGFloat { self == .phone ? 46 : 40 }
    var margin: CGFloat { self == .phone ? 0 : 22 }
    var captionInset: CGFloat { self == .phone ? 4 : 0 }
    var headerBottom: CGFloat { self == .phone ? 16 : 14 }
    var style: BotFormStyle { self == .phone ? .sheet : .panel }
    var optionalLabel: String { self == .phone ? String(localized: "Optional") : String(localized: "optional") }
    var fieldFont: Font { self == .phone ? .callout : .body }
}

struct CreateRoomBody: View {
    @Bindable var model: CreateRoomModel
    let rooms: RoomsModel
    let roster: RosterModel
    let layout: CreateRoomLayout
    var nameFocus: FocusState<Bool>.Binding
    let createBot: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    private static let gap: CGFloat = 10

    private var columns: Int { typeSize.isAccessibilitySize ? 1 : layout.columns }

    var body: some View {
        if rooms.seatableBots.count < RoomRoster.sizeRange.lowerBound {
            CreateRoomFewBots(count: rooms.seatableBots.count, layout: layout, createBot: createBot)
        } else {
            VStack(spacing: 0) {
                header
                    .padding(.horizontal, layout.margin)
                    .padding(.bottom, layout.headerBottom)
                captionRow
                    .padding(.horizontal, layout.margin + layout.captionInset)
                    .padding(.bottom, layout == .phone ? 10 : 8)
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: Self.gap), count: columns), spacing: Self.gap) {
                    ForEach(rooms.seatableBots) { bot in tile(bot) }
                }
                .padding(.horizontal, layout.margin)
            }
            .disabled(model.isCreating)
            .opacity(model.isCreating ? 0.55 : 1)
        }
    }

    private var pickedBots: [BotRow] { model.selected.compactMap { roster.bot(named: $0) } }

    private var header: some View {
        HStack(alignment: typeSize.isAccessibilitySize ? .top : .center, spacing: 12) {
            CreateRoomStack(bots: pickedBots)
            nameField
        }
    }

    private var nameField: some View {
        let shape = RoundedRectangle(cornerRadius: layout.style.fieldRadius, style: .continuous)
        let refused = model.nameTooLong
        let wraps = typeSize.isAccessibilitySize
        let layoutOfField = wraps ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(spacing: 8))
        return layoutOfField {
            PalTextField(
                "", text: $model.name, prompt: Text(model.autoName(roster: roster) ?? String(localized: "Group chat name")),
                axis: wraps ? .vertical : nil
            )
            .font(layout.fieldFont)
            .foregroundStyle(PalTokens.textPrimary)
            .lineLimit(1...(wraps ? 4 : 1))
            .focused(nameFocus)
            .onChange(of: model.name) { _, now in
                if now.contains(where: \.isNewline) { model.name = String(now.filter { !$0.isNewline }) }
            }
            .accessibilityLabel(Text("Group chat name"))
            .accessibilityIdentifier("roomNameField")
            Text(layout.optionalLabel)
                .font(.ramp(iOS: .footnote, mac: .subheadline))
                .foregroundStyle(PalTokens.textTertiary)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, wraps ? 10 : 0)
        .frame(minHeight: layout.fieldHeight)
        .frame(maxWidth: .infinity)
        .background(layout.style.fieldFill, in: shape)
        .overlay { shape.strokeBorder(refused ? Color(theme.palette.destructive) : PalTokens.fieldBorder, lineWidth: 1) }
        .contentShape(shape)
        .onTapGesture { nameFocus.wrappedValue = true }
    }

    private var captionRow: some View {
        let stacked = typeSize.isAccessibilitySize
        let rowLayout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 6)) : AnyLayout(HStackLayout())
        return rowLayout {
            Text("Bots")
                .font(.ramp(iOS: .footnote, mac: .subheadline).weight(.medium))
                .foregroundStyle(PalTokens.textSecondary)
                .accessibilityIdentifier("createRoomBotsCaption")
            if !stacked { Spacer(minLength: 8) }
            CreateRoomCountTag(count: model.selected.count, isFull: model.isFull)
        }
    }

    private func tile(_ bot: BotRow) -> some View {
        let isSelected = model.selected.contains(bot.name)
        return CreateRoomTile(
            bot: bot, isSelected: isSelected, isDimmed: !isSelected && model.isFull, layout: layout
        ) { model.toggle(bot.name) }
    }
}

private struct CreateRoomCountTag: View {
    let count: Int
    let isFull: Bool

    var body: some View {
        Text("\(count) of \(RoomRoster.sizeRange.upperBound) picked")
            .font(.ramp(iOS: .footnote, mac: .subheadline).weight(.medium))
            .foregroundStyle(isFull ? PalTokens.inverseText : PalTokens.textSecondary)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .background(isFull ? PalTokens.inverseFill : PalTokens.control, in: Capsule())
    }
}

private struct CreateRoomStack: View {
    let bots: [BotRow]

    @Environment(\.hermesTheme) private var theme

    private static let size: CGFloat = 34

    var body: some View {
        if bots.isEmpty {
            Circle()
                .strokeBorder(PalTokens.fieldBorder, style: StrokeStyle(lineWidth: 1.5, dash: [3, 3]))
                .frame(width: Self.size, height: Self.size)
                .overlay { PalIcon("person.2", ink: .tertiary).font(.footnote).accessibilityHidden(true) }
                .accessibilityHidden(true)
        } else {
            let overlap = (bots.count > 4 ? 0.42 : 0.27) * Self.size
            HStack(spacing: -overlap) {
                ForEach(bots) { bot in
                    BotAvatarView(spec: bot.spec, size: Self.size * 1.15, animated: false)
                        .frame(width: Self.size, height: Self.size)
                        .shadow(color: PalTokens.content, radius: 0, x: 1)
                        .shadow(color: PalTokens.content, radius: 0, x: -1)
                }
            }
            .fixedSize()
            .accessibilityHidden(true)
        }
    }
}

private struct CreateRoomTile: View {
    let bot: BotRow
    let isSelected: Bool
    let isDimmed: Bool
    let layout: CreateRoomLayout
    let action: () -> Void

    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: 16, style: .continuous) }

    var body: some View {
        Button(action: action) {
            VStack(spacing: 8) {
                BotAvatarView(spec: bot.spec, size: layout.tileAvatar * 1.15, animated: false)
                    .frame(width: layout.tileAvatar, height: layout.tileAvatar)
                Text(bot.displayName)
                    .font(.ramp(iOS: .footnote, mac: .subheadline))
                    .foregroundStyle(isSelected ? PalTokens.textPrimary : PalTokens.textSecondary)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity)
            .frame(minHeight: layout.tileHeight)
            .background(isSelected ? PalTokens.selected : PalTokens.chipFill, in: shape)
            .overlay {
                if isSelected { shape.strokeBorder(PalTokens.textPrimary, lineWidth: 2) }
            }
            .overlay(alignment: .topTrailing) {
                if isSelected {
                    PalIcon("checkmark", ink: .onInverseFill)
                        .font(.caption2.weight(.bold))
                        .frame(width: 18, height: 18)
                        .background(PalTokens.inverseFill, in: Circle())
                        .padding(7)
                        .accessibilityHidden(true)
                }
            }
            .opacity(isDimmed ? 0.38 : 1)
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .disabled(isDimmed)
        .accessibilityLabel(Text(bot.displayName))
        .accessibilityIdentifier("roomPick-\(bot.name)")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

private struct CreateRoomFewBots: View {
    let count: Int
    let layout: CreateRoomLayout
    let createBot: () -> Void

    private var message: String {
        count == 1
            ? String(localized: "Only 1 bot can join a group chat right now. Create another bot, then start the group.")
            : String(localized: "No bot can join a group chat right now. Create two bots, then start the group.")
    }

    var body: some View {
        VStack(spacing: 6) {
            PalIcon("person.2", ink: .secondary)
                .font(.title3)
                .frame(width: 52, height: 52)
                .background(PalTokens.control, in: Circle())
                .padding(.bottom, 6)
                .accessibilityHidden(true)
            Text("Group chats need 2 bots")
                .hermesText(.sheetTitle)
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.center)
            Text(message)
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 330)
            Button("Create New Bot", action: createBot)
                .glassButtonStyle(prominent: true)
                .padding(.top, 12)
                .accessibilityIdentifier("createRoomNewBot")
        }
        .padding(.horizontal, 24)
        .padding(.top, layout == .phone ? 110 : 56)
        .padding(.bottom, 24)
        .frame(maxWidth: .infinity)
    }
}
