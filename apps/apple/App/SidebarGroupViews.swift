import PalDesign
import PalRoster
import SwiftUI

struct SidebarGroupMetrics {
    let headerHeight: CGFloat
    let titleSize: CGFloat
    let horizontalInset: CGFloat

    static let mac = SidebarGroupMetrics(headerHeight: 24, titleSize: 11, horizontalInset: 6)
    static let phone = SidebarGroupMetrics(headerHeight: 30, titleSize: 13, horizontalInset: 16)
}

extension SidebarSection {
    var title: String { name ?? SidebarGroupsModel.ungroupedTitle }
}

struct SidebarGroupHeader: View {
    let section: SidebarSection
    let model: SidebarGroupsModel
    let metrics: SidebarGroupMetrics

    @State private var hovering = false

    var body: some View {
        Button {
            withAnimation(.snappy(duration: 0.22)) { model.toggle(section) }
        } label: {
            HStack(spacing: 4) {
                PalIcon("chevron.down", ink: .tertiary)
                    .font(.system(size: metrics.titleSize - 2, weight: .bold))
                    .rotationEffect(.degrees(section.isCollapsed ? -90 : 0))
                    .frame(width: metrics.titleSize)
                Text(section.title)
                    .font(.system(size: metrics.titleSize, weight: .semibold))
                    .foregroundStyle(PalTokens.textSecondary)
                    .lineLimit(1)
                if section.isCollapsed, section.hasUnread {
                    Circle()
                        .fill(Color.orange)
                        .frame(width: 6, height: 6)
                        .padding(.leading, 1)
                        .accessibilityIdentifier("groupUnreadDot-\(section.id)")
                }
                Spacer(minLength: 0)
                Text("\(section.bots.count)")
                    .font(.system(size: metrics.titleSize, weight: .medium).monospacedDigit())
                    .foregroundStyle(PalTokens.textTertiary)
            }
            .padding(.horizontal, metrics.horizontalInset)
            .frame(height: metrics.headerHeight)
            .background(hovering ? PalTokens.hover : Color.clear, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .contextMenu { menu }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(headerLabel))
        .accessibilityValue(Text(section.isCollapsed ? "Collapsed" : "Expanded"))
        .accessibilityHint(Text(section.isCollapsed ? "Shows the bots in this group" : "Hides the bots in this group"))
        .accessibilityAddTraits(.isHeader)
        .accessibilityAction(named: Text("Rename Group")) { rename() }
        .accessibilityIdentifier("groupHeader-\(section.id)")
    }

    private var headerLabel: String {
        var parts = [section.title, String(localized: "\(section.bots.count) bots")]
        if section.isCollapsed, section.hasUnread { parts.append(String(localized: "unread")) }
        return parts.joined(separator: ", ")
    }

    @ViewBuilder
    private var menu: some View {
        if let groupID = section.groupID {
            Button { rename() } label: { Label("Rename Group", palIcon: "square.and.pencil") }
                .accessibilityIdentifier("renameGroupAction")
            Button(role: .destructive) { model.delete(groupID) } label: { Label("Delete Group", palIcon: "trash", ink: .destructive) }
                .accessibilityIdentifier("deleteGroupAction")
        }
    }

    private func rename() {
        guard let groupID = section.groupID else { return }
        model.prompt = .rename(group: groupID, current: section.title)
    }
}

struct SidebarRows<Row: View>: View {
    let roster: RosterModel
    let metrics: SidebarGroupMetrics
    let rowSpacing: CGFloat
    let flat: [BotRow]
    @ViewBuilder let row: (BotRow, Bool) -> Row

    var body: some View {
        if roster.groupsModel.showsGroups {
            ForEach(roster.groupsModel.sections) { section in
                SidebarGroupSection(section: section, roster: roster, metrics: metrics, rowSpacing: rowSpacing) { row($0, true) }
            }
        } else {
            ForEach(flat) { row($0, false) }
        }
    }
}

struct SidebarGroupSection<Row: View>: View {
    let section: SidebarSection
    let roster: RosterModel
    let metrics: SidebarGroupMetrics
    let rowSpacing: CGFloat
    @ViewBuilder let row: (BotRow) -> Row

    var body: some View {
        let model = roster.groupsModel
        VStack(spacing: rowSpacing) {
            SidebarGroupHeader(section: section, model: model, metrics: metrics)
                .sidebarDropTarget(model: model, section: section, before: nil, line: .below)
            if !section.isCollapsed {
                ForEach(section.bots, id: \.self) { name in
                    if let bot = roster.bot(named: name) {
                        row(bot)
                            .draggable(bot.name)
                            .sidebarDropTarget(model: model, section: section, before: name, line: .above)
                    }
                }
                Color.clear
                    .frame(height: 6)
                    .sidebarDropTarget(model: model, section: section, before: nil, line: .above)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("group-\(section.id)")
    }
}

private enum DropLine { case above, below }

private struct SidebarDropTarget: ViewModifier {
    let model: SidebarGroupsModel
    let section: SidebarSection
    let before: String?
    let line: DropLine

    @State private var targeted = false
    @Environment(\.hermesTheme) private var theme

    func body(content: Content) -> some View {
        content
            .overlay(alignment: line == .above ? .top : .bottom) {
                if targeted {
                    HStack(spacing: 0) {
                        Circle()
                            .strokeBorder(Color(theme.palette.accentBlue), lineWidth: 1.5)
                            .frame(width: 6, height: 6)
                        Capsule()
                            .fill(Color(theme.palette.accentBlue))
                            .frame(height: 2)
                    }
                    .padding(.horizontal, 6)
                    .offset(y: line == .above ? -1 : 1)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
                    .accessibilityIdentifier("dropInsertionLine")
                }
            }
            .dropDestination(for: String.self) { items, _ in
                guard let bot = items.first else { return false }
                model.drop(bot, into: section, before: before)
                return true
            } isTargeted: { targeted = $0 }
    }
}

extension View {
    fileprivate func sidebarDropTarget(model: SidebarGroupsModel, section: SidebarSection, before: String?, line: DropLine) -> some View {
        modifier(SidebarDropTarget(model: model, section: section, before: before, line: line))
    }
}

struct MoveToGroupMenu: View {
    let bot: BotRow
    let model: SidebarGroupsModel

    var body: some View {
        let current = model.groups.groupID(of: bot.name)
        Menu {
            ForEach(model.groups.groups) { group in
                Button { model.assign(bot.name, to: group.id) } label: {
                    if group.id == current { Label(group.name, palIcon: "checkmark") } else { Text(group.name) }
                }
                .accessibilityIdentifier("moveToGroup-\(group.id)")
            }
            if current != nil {
                Button { model.assign(bot.name, to: nil) } label: { Text(SidebarGroupsModel.ungroupedTitle) }
                    .accessibilityIdentifier("moveToGroup-ungrouped")
            }
            if !model.groups.groups.isEmpty || current != nil { Divider() }
            Button { model.prompt = .newGroup(bot: bot.name) } label: { Text("New Group…") }
                .accessibilityIdentifier("moveToNewGroup")
        } label: {
            Label("Move to Group", palIcon: "folder")
        }
        .accessibilityIdentifier("moveToGroupMenu")
    }
}

struct GroupNameForm {
    static func title(_ prompt: SidebarGroupPrompt) -> LocalizedStringKey {
        switch prompt {
        case .newGroup: "New Group"
        case .rename: "Rename Group"
        }
    }

    static func initialName(_ prompt: SidebarGroupPrompt) -> String {
        if case .rename(_, let current) = prompt { current } else { "" }
    }
}
