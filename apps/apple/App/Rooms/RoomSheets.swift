import PalBotProfile
import PalDesign
import SwiftUI

private struct RoomNameField: View {
    let label: String
    let prompt: String
    @Binding var text: String
    let identifier: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        PalTextField("", text: $text, prompt: Text(prompt))
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .background(Color(theme.palette.groupedCard), in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
            .padding(.horizontal, PalMetrics.screenMargin)
            .accessibilityLabel(Text(label))
            .accessibilityIdentifier(identifier)
    }
}

private struct RoomActionButton: View {
    let title: String
    let isBusy: Bool
    let isEnabled: Bool
    let identifier: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            #if os(macOS)
            HStack(spacing: 8) {
                if isBusy { ProgressView().controlSize(.small) }
                Text(title)
            }
            #else
            if isBusy { ProgressView() } else { PalIcon("checkmark", ink: .onInverseFill).fontWeight(.semibold) }
            #endif
        }
        .glassButtonStyle(prominent: true)
        .disabled(isBusy || !isEnabled)
        .accessibilityLabel(Text(title))
        .accessibilityIdentifier(identifier)
    }
}

struct RoomDetailsSheet: View {
    let model: RoomModel
    let roster: RosterModel

    @State private var name = ""
    @State private var isRenaming = false
    private var dismiss = SheetDismiss()

    private var canSaveName: Bool {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return model.canRename && !isRenaming && !trimmed.isEmpty && trimmed != model.room.name
    }

    var body: some View {
        SheetChrome(
            title: String(localized: "Group Chat"),
            accessibilityIdentifier: "roomDetailsSheet",
            onLeading: { dismiss() },
            trailing: {
                RoomActionButton(
                    title: String(localized: "Save"),
                    isBusy: isRenaming,
                    isEnabled: canSaveName,
                    identifier: "roomRenameSave"
                ) { save() }
            },
            content: {
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        SectionCaption(String(localized: "Name"), accessibilityIdentifier: "roomDetailsNameCaption")
                            .padding(.bottom, PalMetrics.captionToCardGap)
                        RoomNameField(
                            label: String(localized: "Group chat name"), prompt: String(localized: "Group chat name"),
                            text: $name, identifier: "roomRenameField"
                        )
                        .disabled(!model.canRename)
                        .onSubmit { save() }
                        SectionCaption(String(localized: "Bots"), accessibilityIdentifier: "roomDetailsBotsCaption")
                            .padding(.top, PalMetrics.cardGap)
                            .padding(.bottom, PalMetrics.captionToCardGap)
                        GroupedCard(accessibilityIdentifier: "roomDetailsBots") {
                            ForEach(model.room.members) { member in
                                LeadingSettingsRow(
                                    title: member.displayName,
                                    value: "@\(member.handle)",
                                    leadingSpacing: 12,
                                    accessibilityIdentifier: "roomDetailsMember-\(member.memberID)",
                                    leading: { RoomMemberAvatar(member: member, roster: roster, size: 30) }
                                )
                            }
                        }
                    }
                    .padding(.top, 8)
                    .padding(.bottom, 32)
                }
                .scrollDismissesKeyboard(.interactively)
            }
        )
        .onAppear { name = model.room.name }
    }

    private func save() {
        guard canSaveName else { return }
        isRenaming = true
        Task {
            let renamed = await model.rename(to: name)
            isRenaming = false
            if renamed { dismiss() }
        }
    }
}
