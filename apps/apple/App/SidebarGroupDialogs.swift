import PalDesign
import SwiftUI

extension View {
    #if os(iOS)
    func sidebarGroupDialogs(roster: RosterModel) -> some View {
        modifier(SidebarGroupDialogs(model: roster.groupsModel, roster: roster))
    }
    #else
    func sidebarGroupDialogs(roster: RosterModel) -> some View { self }
    #endif
}

#if os(iOS)

private struct SidebarGroupDialogs: ViewModifier {
    let model: SidebarGroupsModel
    let roster: RosterModel

    @State private var groupName = ""
    @State private var pendingNewGroup: String?

    private var moving: BotRow? { model.movingBot.flatMap { roster.bot(named: $0) } }

    func body(content: Content) -> some View {
        content
            .alert(
                model.prompt.map { GroupNameForm.title($0) } ?? "",
                isPresented: Binding(get: { model.prompt != nil }, set: { if !$0 { model.prompt = nil } })
            ) {
                TextField("Group name", text: $groupName)
                Button("Cancel", role: .cancel) {}
                Button("Save") {
                    if let prompt = model.prompt { model.submit(prompt, name: groupName) }
                }
            }
            .onChange(of: model.prompt) { _, prompt in
                groupName = prompt.map(GroupNameForm.initialName) ?? ""
            }
            .sheet(
                isPresented: Binding(get: { moving != nil }, set: { if !$0 { model.movingBot = nil } }),
                onDismiss: {
                    guard let bot = pendingNewGroup else { return }
                    pendingNewGroup = nil
                    model.prompt = .newGroup(bot: bot)
                },
                content: {
                    if let bot = moving {
                        MoveToGroupSheet(bot: bot, model: model) { pendingNewGroup = bot.name }
                    }
                }
            )
    }
}

private struct MoveToGroupSheet: View {
    let bot: BotRow
    let model: SidebarGroupsModel
    let createGroup: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dismiss) private var dismiss

    private static let optionHeight: CGFloat = 46

    var body: some View {
        let current = model.groups.groupID(of: bot.name)
        VStack(spacing: 0) {
            Text("Move \(bot.displayName) to group")
                .font(.system(size: 12.5))
                .foregroundStyle(PalTokens.textSecondary)
                .padding(.vertical, 14)
                .accessibilityAddTraits(.isHeader)
            ForEach(model.groups.groups) { group in
                option(group.name, isCurrent: group.id == current, identifier: "moveToGroup-\(group.id)") {
                    model.assign(bot.name, to: group.id)
                }
            }
            if current != nil {
                option(SidebarGroupsModel.ungroupedTitle, isCurrent: false, identifier: "moveToGroup-ungrouped") {
                    model.assign(bot.name, to: nil)
                }
            }
            option(String(localized: "New Group…"), isCurrent: true, identifier: "moveToNewGroup") { createGroup() }
        }
        .padding(.bottom, 8)
        .presentationDetents([.height(CGFloat(model.groups.groups.count + (current == nil ? 1 : 2)) * Self.optionHeight + 70)])
        .presentationDragIndicator(.visible)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("moveToGroupSheet")
    }

    private func option(_ title: String, isCurrent: Bool, identifier: String, action: @escaping () -> Void) -> some View {
        Button {
            action()
            dismiss()
        } label: {
            Text(title)
                .font(.system(size: 17, weight: isCurrent ? .semibold : .regular))
                .foregroundStyle(Color(theme.palette.accentBlue))
                .frame(maxWidth: .infinity)
                .frame(height: Self.optionHeight)
                .overlay(alignment: .top) { PalHairline() }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }
}
#endif
