import PalBotProfile
import PalDesign
import SwiftUI

struct SpeechAreaColumn: View {
    let model: SpeechMemoryModel
    let area: SpeechMemoryArea
    let group: SpeechProviderGroup

    private var key: String { "speechMemory-\(area.rawValue)" }
    private var effectiveProvider: String { group.selected.isEmpty && area == .tts ? "edge" : group.selected }
    private var isChoosing: Bool { model.choice(area) == .working(.choosing) }

    var body: some View {
        VStack(alignment: .leading, spacing: SettingsColumnMetrics.gap) {
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                SettingsRowGroup(identifier: key) {
                    SettingsPlainRow(title: title, isHeader: true, tile: tile) { EmptyView() }
                        .accessibilityAddTraits(.isHeader)
                    providerRow
                    if let voice = group.voice, effectiveProvider == "edge" {
                        voiceRow(voice)
                    }
                }
                if let notice = model.choice(area).notice(working: String(localized: "Saving…")) {
                    SettingsNoticeLine(notice: notice, identifier: "\(key)-choice-status")
                }
            }
            ForEach(group.providers.filter { $0.keyName != nil }) { provider in
                keyCard(provider)
            }
        }
    }

    private var title: String {
        switch area {
        case .tts: String(localized: "Voice")
        case .memory: String(localized: "Memory")
        }
    }

    private var tile: SettingsRowTile {
        switch area {
        case .tts: SettingsRowTile(symbol: "mic", tone: .bad)
        case .memory: SettingsRowTile(symbol: "sparkles", tone: .accent)
        }
    }

    private var providerRow: some View {
        let builtIn = SettingsMenuOption(value: "", label: String(localized: "Built-in only"))
        let options = (area == .memory ? [builtIn] : []) + group.providers.map { SettingsMenuOption(value: $0.id, label: $0.name) }
        return SettingsMenuRow(
            title: String(localized: "Provider"),
            current: options.first { $0.value == effectiveProvider }?.label ?? effectiveProvider,
            options: options,
            selection: Binding(get: { effectiveProvider }, set: { choice in Task { await model.choose(area, provider: choice) } }),
            identifier: "\(key)-provider"
        )
        .disabled(isChoosing)
    }

    private func voiceRow(_ voice: SpeechVoice) -> some View {
        SettingsMenuRow(
            title: String(localized: "Voice"),
            current: voice.options.first { $0.id == voice.current }?.label ?? voice.current,
            options: voice.options.map { SettingsMenuOption(value: $0.id, label: $0.label) },
            selection: Binding(get: { voice.current }, set: { choice in Task { await model.choose(.tts, provider: "edge", voice: choice) } }),
            identifier: "\(key)-voice"
        )
        .disabled(isChoosing)
    }

    private func keyCard(_ provider: SpeechMemoryProvider) -> some View {
        let target = SpeechMemoryModel.Target(area: area, provider: provider)
        return SettingsKeyCard(
            identifier: "\(key)-\(provider.id)",
            title: String(localized: "\(provider.name) key"),
            subtitle: provider.note,
            isSet: provider.keySet,
            canRemove: provider.canRemove,
            isBusy: model.isWorking(area, provider.id),
            setTitle: String(localized: "Set key"),
            replaceTitle: String(localized: "Replace key"),
            removeTitle: String(localized: "Remove key"),
            notice: model.status(area, provider.id).notice(working: String(localized: "Removing…")),
            set: { model.beginKeyEntry(target) },
            remove: { model.pendingRemoval = target }
        )
    }
}

extension SpeechMemoryModel.RowStatus {
    func notice(working: String) -> SettingsNotice? {
        switch self {
        case .idle: nil
        case .working: .info(working)
        case .succeeded(let text): .info(text)
        case .failed(let text): .failure(text)
        }
    }
}
