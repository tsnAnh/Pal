#if os(macOS)
import PalDesign
import PalRoster
import SwiftUI

struct MacGroupName: View {
    let prompt: SidebarGroupPrompt
    let model: SidebarGroupsModel

    @FocusState private var focused: Bool
    @State private var name: String

    init(prompt: SidebarGroupPrompt, model: SidebarGroupsModel) {
        self.prompt = prompt
        self.model = model
        _name = State(initialValue: GroupNameForm.initialName(prompt))
    }

    private var canSave: Bool { SidebarGroups.validName(name) != nil }

    var body: some View {
        VStack(spacing: 0) {
            Text(GroupNameForm.title(prompt))
                .font(.system(size: 13))
                .foregroundStyle(PalTokens.textPrimary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 15)
                .padding(.leading, PalMetrics.macPanelTitleClearance)
                .frame(height: 49)
                .accessibilityAddTraits(.isHeader)
            PalHairline(color: PalTokens.panelBorder)
            PalTextField("", text: $name)
                .font(.system(size: 13))
                .foregroundStyle(PalTokens.textPrimary)
                .focused($focused)
                .onSubmit(save)
                .padding(.horizontal, 12)
                .frame(height: 34)
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(PalTokens.fieldBorder, lineWidth: 1))
                .padding(15)
                .accessibilityLabel(Text("Group name"))
                .accessibilityIdentifier("groupNameField")
            PalHairline(color: PalTokens.panelBorder)
            HStack(spacing: 7) {
                Spacer()
                Button("Cancel") { model.prompt = nil }
                    .glassButtonStyle()
                    .palCancelShortcut()
                    .accessibilityIdentifier("groupNameCancel")
                Button("Save", action: save)
                    .glassButtonStyle(prominent: true)
                    .disabled(!canSave)
                    .accessibilityIdentifier("groupNameSave")
            }
            .padding(.trailing, 11)
            .frame(height: 52)
        }
        .task {
            for _ in 0..<10 where !focused {
                focused = true
                try? await Task.sleep(for: .milliseconds(120))
            }
        }
    }

    private func save() {
        guard canSave else { return }
        model.submit(prompt, name: name)
        model.prompt = nil
    }
}
#endif
