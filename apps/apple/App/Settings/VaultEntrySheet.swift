import PalDesign
import PalSettings
import SwiftUI

struct VaultEntrySheet: View {
    enum Mode {
        case add
        case edit(VaultEntry)
    }

    private enum Choice: Hashable {
        case login
        case apiKey
    }

    let model: VaultModel
    let api: SettingsAPI
    let mode: Mode
    let close: () -> Void

    @State private var choice = Choice.login
    @State private var login = VaultLoginDraft()
    @State private var apiKey = VaultAPIKeyDraft()
    @State private var edit: VaultEditDraft?

    init(model: VaultModel, api: SettingsAPI, mode: Mode, close: @escaping () -> Void) {
        self.model = model
        self.api = api
        self.mode = mode
        self.close = close
        if case .edit(let entry) = mode { _edit = State(initialValue: VaultEditDraft(entry: entry)) }
    }

    private var isAdding: Bool {
        if case .add = mode { true } else { false }
    }

    private var title: String {
        guard isAdding else { return String(localized: "Edit") }
        return choice == .login ? String(localized: "Add Login") : String(localized: "Add API Key")
    }

    private var isComplete: Bool {
        if isAdding { return choice == .login ? login.isComplete : apiKey.isComplete }
        return edit?.isComplete ?? false
    }

    private var hasInput: Bool {
        if case .edit(let entry) = mode { return edit != VaultEditDraft(entry: entry) }
        return login != VaultLoginDraft() || apiKey != VaultAPIKeyDraft()
    }

    private var footnote: String? {
        switch (isAdding, fieldSet) {
        case (true, .login): "Passwords are stored encrypted on the computer that runs Pal. Your Bots can use them but never read them."
        case (true, _): "API keys are stored encrypted on the computer that runs Pal. Your Bots can use them but never read them."
        case (false, .login): "Leave the password blank to keep the current one."
        case (false, .apiKey): "Leave the API key blank to keep the current one."
        case (false, .nameOnly): nil
        }
    }

    private var fieldSet: VaultFieldSet {
        if isAdding { return choice == .login ? .login : .apiKey }
        switch edit?.kind {
        case .login: return .login
        case .apiKey: return .apiKey
        default: return .nameOnly
        }
    }

    private var prefix: String { isAdding ? "vaultAdd" : "vaultEdit" }

    var body: some View {
        SheetChrome(
            title: title, accessibilityIdentifier: "\(prefix)Sheet", onLeading: close,
            trailing: { saveButton },
            content: {
                ScrollView {
                    VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
                        if isAdding { kindPicker }
                        fieldsCard
                        if let footnote { CardFootnote(footnote, accessibilityIdentifier: "\(prefix)Footnote") }
                    }
                }
                .scrollDismissesKeyboard(.interactively)
            }
        )
        .palEscapePolicy(EscapePolicy(blocking: .unsavedInput, when: hasInput))
        .onDisappear(perform: clearSecrets)
    }

    private var saveButton: some View {
        Button {
            Task {
                if await save() {
                    clearSecrets()
                    close()
                }
            }
        } label: {
            HStack(spacing: 6) {
                if model.isBusy { ProgressView().controlSize(.small) }
                Text("Save")
            }
        }
        .glassButtonStyle(prominent: true)
        .disabled(!isComplete || model.isBusy)
        .accessibilityIdentifier(isAdding ? "vaultSaveButton" : "vaultEditSaveButton")
    }

    private var kindPicker: some View {
        Picker("Kind", selection: $choice) {
            Text("Login").tag(Choice.login)
            Text("API key").tag(Choice.apiKey)
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .padding(.horizontal, PalMetrics.screenMargin)
        .accessibilityIdentifier("vaultKindPicker")
    }

    @ViewBuilder
    private var fieldsCard: some View {
        let id = "\(prefix)Fields"
        if !isAdding {
            VaultFieldsCard(
                fields: fieldSet, identifier: id, label: editBinding(\.label), website: editBinding(\.website),
                loginIdentifier: editBinding(\.identifier), secret: editBinding(\.secret))
        } else if choice == .login {
            VaultFieldsCard(
                fields: .login, identifier: id, label: $login.label, website: $login.website,
                loginIdentifier: $login.identifier, secret: $login.password)
        } else {
            VaultFieldsCard(
                fields: .apiKey, identifier: id, label: $apiKey.label, website: .constant(""),
                loginIdentifier: .constant(""), secret: $apiKey.apiKey)
        }
    }

    private func editBinding(_ path: WritableKeyPath<VaultEditDraft, String>) -> Binding<String> {
        Binding(get: { edit?[keyPath: path] ?? "" }, set: { edit?[keyPath: path] = $0 })
    }

    private func save() async -> Bool {
        switch mode {
        case .add: choice == .login ? await model.add(login, api: api) : await model.add(apiKey, api: api)
        case .edit:
            if let edit { await model.update(edit, api: api) } else { false }
        }
    }

    private func clearSecrets() {
        login.password = ""
        apiKey.apiKey = ""
        edit?.secret = ""
    }
}
