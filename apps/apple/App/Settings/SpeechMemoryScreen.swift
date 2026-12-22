import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct SpeechMemoryScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: SpeechMemoryModel
    private let botName: String
    #if os(macOS)
    @State private var isImporting = false
    @Environment(MacShell.self) private var shell
    #endif

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        let connection = hub.connection
        let profile = hub.roster.bots.first(where: \.isDefault)?.name ?? ""
        botName = profile
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        let client = SpeechMemoryClient(gateway: gateway, profile: profile)
        _model = LazyState { SpeechMemoryModel(client: client, profile: profile, surfaces: connection.surfaces) }
    }

    var body: some View {
        SettingsPage(title: String(localized: "Voice and memory"), identifier: "speechMemoryScreen", back: back) {
            content
        }
        .task { await model.load() }
        .refreshable { await model.load() }
        .macSheet(
            item: Binding(get: { model.keyEntry }, set: { if $0 == nil { model.cancelKeyEntry() } }),
            size: .compact
        ) { target in
            keyEntrySheet(target)
        }
        .macConfirm(item: Binding(get: { model.pendingRemoval }, set: { model.pendingRemoval = $0 })) { target in
            MacDialogContent(
                String(localized: "Remove this key?"),
                message: String(localized: "\(target.provider.name) stops working until you set a key again."),
                actions: [
                    MacDialogAction("Remove", role: .destructive, identifier: "speechMemoryRemoveConfirm") { Task { await model.remove(target) } },
                    MacDialogAction("Cancel", role: .cancel) { model.pendingRemoval = nil },
                ]
            )
        }
        #if os(macOS)
        .modifier(MacImportMemoryPresenter(hub: hub, isPresented: $isImporting))
        .onChange(of: shell.pendingImportMemory, initial: true) { _, pending in
            guard pending else { return }
            shell.pendingImportMemory = false
            isImporting = true
        }
        #endif
    }

    @ViewBuilder
    private var content: some View {
        if let settings = model.settings {
            VStack(alignment: .leading, spacing: SettingsColumnMetrics.gap) {
                SettingsTwoColumns(phoneSpacing: SettingsColumnMetrics.gap) {
                    SpeechAreaColumn(model: model, area: .tts, group: settings.tts)
                } second: {
                    SpeechAreaColumn(model: model, area: .memory, group: settings.memory)
                    #if os(macOS)
                    MacImportMemoryRow { isImporting = true }
                    #endif
                }
                SettingsFootnote(footnote, identifier: "speechMemoryFootnote")
            }
        } else if model.loadFailed {
            FailureCard(message: String(localized: "Couldn't load your voice and memory settings."), identifier: "speechMemoryFailure") {
                Task { await model.load() }
            }
        } else {
            SettingsCard(identifier: "speechMemoryLoading") {
                LoadingRow(title: String(localized: "Voice and memory"), identifier: "speechMemoryLoadingRow")
            }
        }
    }

    private var footnote: String {
        guard model.loadFailed else { return String(localized: "Keys are never shown after you save them. Changes apply to new chats.") }
        #if os(macOS)
        return String(localized: "Couldn't refresh.")
        #else
        return String(localized: "Couldn't refresh. Pull to try again.")
        #endif
    }

    private func keyEntrySheet(_ target: SpeechMemoryModel.Target) -> some View {
        let name = target.provider.keyName ?? target.provider.name
        return SecretEntryView(
            connectorName: target.provider.name,
            accountLabel: botName,
            purpose: String(localized: "Paste the key for \(name). It is saved for your bot only and can't be read back."),
            fieldLabel: name,
            state: entryState,
            identifiers: SecretEntryIdentifiers(
                field: "speech-memory-key-field", submit: "speech-memory-key-save-button",
                cancel: "speech-memory-key-cancel-button", status: "speech-memory-key-status"
            ),
            onSubmit: { value in Task { await model.submitKey(value) } },
            onCancel: { model.cancelKeyEntry() }
        )
        .secretEntrySheet()
    }

    private var entryState: SecretEntryState {
        switch model.keyEntryState {
        case .idle: .idle
        case .submitting: .submitting
        case .failed(let text): .failure(text)
        }
    }
}
