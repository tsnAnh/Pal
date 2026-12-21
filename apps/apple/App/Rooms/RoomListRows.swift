import PalBotProfile
import PalDesign
import SwiftUI

private struct RoomFace: View {
    let room: Room
    let roster: RosterModel
    let diameter: CGFloat

    var body: some View {
        ZStack {
            ForEach(Array(room.members.prefix(2).enumerated()), id: \.offset) { index, member in
                RoomMemberAvatar(member: member, roster: roster, size: diameter * 0.64)
                    .offset(x: index == 0 ? -diameter * 0.18 : diameter * 0.18, y: index == 0 ? -diameter * 0.14 : diameter * 0.14)
            }
        }
        .frame(width: diameter, height: diameter)
        .accessibilityHidden(true)
    }
}

func memberLine(_ room: Room) -> String {
    room.members.map(\.displayName).formatted(.list(type: .and, width: .narrow))
}

struct RoomsHomeSection: View {
    let rooms: RoomsModel
    let roster: RosterModel
    let router: AppRouter

    @AppStorage("home.roomsCollapsed") private var collapsed = false

    var body: some View {
        VStack(spacing: 0) {
            RoomsSectionHeader(count: rooms.rooms.count, collapsed: $collapsed, metrics: .phone)
                .padding(.top, 8)
            if !collapsed {
                ForEach(rooms.rooms) { room in
                    RouteLink(
                        value: AppRoute.room(roomID: room.roomID),
                        isSelected: router.path.first == .room(roomID: room.roomID),
                        select: { router.openRoom(id: room.roomID) }
                    ) {
                        HStack(spacing: PalMetrics.homeRowGap) {
                            RoomFace(room: room, roster: roster, diameter: PalMetrics.homeRowAvatarSlot)
                            VStack(alignment: .leading, spacing: PalMetrics.homeRowTextGap) {
                                Text(room.name)
                                    .hermesText(.botName)
                                    .foregroundStyle(PalTokens.textPrimary)
                                    .lineLimit(1)
                                Text(memberLine(room))
                                    .hermesText(.botPreview)
                                    .foregroundStyle(PalTokens.textSecondary)
                                    .lineLimit(1)
                            }
                            Spacer(minLength: 0)
                        }
                        .padding(.horizontal, PalMetrics.homeRowInset)
                        .padding(.vertical, PalMetrics.homeRowVerticalPadding)
                        .frame(minHeight: PalMetrics.homeRowPitch)
                        .contentShape(Rectangle())
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(Text("\(room.name), group chat with \(memberLine(room))"))
                    }
                    .buttonStyle(HomeRowButtonStyle())
                    .zoomSource(.room(id: room.roomID))
                    .homeRowDivider(room.id != rooms.rooms.first?.id)
                    .accessibilityIdentifier("roomRow-\(room.roomID)")
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("roomsList")
    }
}

struct RoomsSectionHeader: View {
    let count: Int
    @Binding var collapsed: Bool
    let metrics: SidebarGroupMetrics

    @State private var hovering = false

    var body: some View {
        Button {
            withAnimation(.snappy(duration: 0.22)) { collapsed.toggle() }
        } label: {
            HStack(spacing: 4) {
                PalIcon("chevron.down", ink: .tertiary)
                    .font(.system(metrics.titleStyle, weight: .bold))
                    .imageScale(.small)
                    .rotationEffect(.degrees(collapsed ? -90 : 0))
                Text("Group chats")
                    .font(.system(metrics.titleStyle, weight: .semibold))
                    .foregroundStyle(PalTokens.textSecondary)
                    .lineLimit(1)
                Spacer(minLength: 0)
                Text("\(count)")
                    .font(.system(metrics.titleStyle, weight: .medium).monospacedDigit())
                    .foregroundStyle(PalTokens.textTertiary)
            }
            .padding(.horizontal, metrics.horizontalInset)
            .frame(minHeight: metrics.headerHeight)
            .background(hovering ? PalTokens.hover : Color.clear, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("Group chats, \(count)"))
        .accessibilityValue(Text(collapsed ? "Collapsed" : "Expanded"))
        .accessibilityAddTraits(.isHeader)
        .accessibilityIdentifier("roomsHeader")
    }
}

#if os(macOS)
struct MacRoomRows: View {
    let rooms: RoomsModel
    let roster: RosterModel
    let router: AppRouter

    @State private var collapsed = false

    var body: some View {
        RoomsSectionHeader(count: rooms.rooms.count, collapsed: $collapsed, metrics: .mac)
            .padding(.top, 8)
        if !collapsed {
            ForEach(rooms.rooms) { room in
                MacRoomRow(room: room, roster: roster, router: router)
            }
        }
    }
}

private struct MacRoomRow: View {
    let room: Room
    let roster: RosterModel
    let router: AppRouter

    @State private var hovering = false

    private var isSelected: Bool { router.path.first == .room(roomID: room.roomID) }

    var body: some View {
        Button { router.openRoom(id: room.roomID) } label: {
            HStack(spacing: MacMetrics.rowSpacing) {
                RoomMemberCluster(room: room, roster: roster, size: MacRoomMetrics.rowBlob, overlap: MacRoomMetrics.rowOverlap, limit: 2)
                    .frame(minWidth: MacMetrics.rowAvatar, alignment: .leading)
                Text(room.name)
                    .hermesText(.botName)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, MacMetrics.rowInset)
            .frame(minHeight: MacMetrics.rowHeight)
            .background(
                isSelected ? PalTokens.selected : hovering ? PalTokens.hover : Color.clear,
                in: RoundedRectangle(cornerRadius: 8, style: .continuous)
            )
            .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text("\(room.name), group chat with \(memberLine(room))"))
        }
        .buttonStyle(.plain)
        .boundedToColumn()
        .onHover { hovering = $0 }
        .accessibilityIdentifier("roomRow-\(room.roomID)")
    }
}

enum MacRoomMetrics {
    static let rowBlob: CGFloat = 16
    static let rowOverlap: CGFloat = 5
    static let headerBlob: CGFloat = 20
    static let headerOverlap: CGFloat = 7
}
#endif
