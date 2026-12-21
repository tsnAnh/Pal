import PalBotProfile
import PalDesign
import SwiftUI

struct BotKeysScreen: View {
    @State private var model: BotKeysModel
    @State private var openKeyName: String?
    let displayName: String
    let spec: BotAvatarSpec?

    init(model: BotKeysModel, displayName: String, spec: BotAvatarSpec?) {
        _model = State(initialValue: model)
        self.displayName = displayName
        self.spec = spec
    }

    var body: some View {
        BotSettingsScreen(
            title: openRow?.label ?? String(localized: "Keys"), identifier: "botKeysScreen",
            depth: openRow == nil ? 0 : 1, spacing: PalMetrics.cardGap, back: { openKeyName = nil },
            content: { content }
        )
        .task { await model.load() }
        .refreshable { await model.load() }
        .macSheet(item: Binding(get: { model.entry }, set: { if $0 == nil { model.cancel() } }), size: .compact) { row in
            entrySheet(row)
        }
        .macConfirm(item: Binding(get: { model.pendingRemoval }, set: { model.pendingRemoval = $0 })) { row in
            MacDialogContent(
                String(localized: "Remove this key?"),
                message: String(localized: "\(row.label) stops working for \(displayName) until you set a key again."),
                actions: [
                    MacDialogAction("Remove", role: .destructive, identifier: "botKeysRemoveConfirm") { Task { await model.remove(row) } },
                    MacDialogAction("Cancel", role: .cancel) { model.pendingRemoval = nil },
                ]
            )
        }
    }

    private var openRow: BotKeyRow? {
        #if os(macOS)
        openKeyName.flatMap { name in model.groups.lazy.flatMap(\.keys).first { $0.name == name } }
        #else
        nil
        #endif
    }

    @ViewBuilder
    private var content: some View {
        switch model.phase {
        case .loading:
            DelayedProgressView().frame(maxWidth: .infinity).padding(.top, 24).accessibilityIdentifier("botKeysLoading")
        case .failed:
            FailureCard(message: String(localized: "Couldn't load this bot's keys."), identifier: "botKeysFailure") {
                Task { await model.load() }
            }
        case .ready:
            readyContent
        }
    }

    private var readyContent: some View {
        VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
            if let row = openRow {
                keyCard(row)
            } else {
                #if os(iOS)
                if !model.groups.isEmpty { hero }
                #endif
                ForEach(model.groups) { group in
                    section(group)
                }
            }
            SettingsFootnote(
                String(localized: "Keys are never shown after you save them. A new key applies to new chats."),
                identifier: "botKeysFootnote")
        }
        #if os(macOS)
        .padding(.horizontal, PalMetrics.screenMargin)
        #endif
    }

    #if os(iOS)
    private var hero: some View {
        let keys = model.groups.flatMap(\.keys)
        let setCount = keys.count { $0.isSet }
        return HStack(spacing: 14) {
            if let spec { BotAvatarView(spec: spec, size: 48, animated: false) }
            VStack(alignment: .leading, spacing: 2) {
                Text(displayName)
                    .hermesText(.rowTitle)
                    .fontWeight(.semibold)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Text(keys.count == 1 ? String(localized: "\(setCount) of 1 key set") : String(localized: "\(setCount) of \(keys.count) keys set"))
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .accessibilityIdentifier("botKeysSummary")
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, SettingsSurface.noticeInset)
        .accessibilityElement(children: .combine)
    }
    #endif

    private func section(_ group: BotKeyGroup) -> some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SettingsCaption(group.label, identifier: "botKeysCaption-\(group.id)")
            #if os(macOS)
            MacBotKeyList(group: group) { openKeyName = $0.name }
            #else
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap + 4) {
                ForEach(group.keys) { row in
                    keyCard(row)
                }
            }
            #endif
        }
    }

    private func keyCard(_ row: BotKeyRow) -> some View {
        SettingsKeyCard(
            identifier: "botKeys-\(row.name)",
            title: row.label,
            subtitle: row.name,
            monospacedSubtitle: true,
            symbol: "key",
            isSet: row.isSet,
            canRemove: row.isSet,
            isBusy: model.isWorking(row),
            setTitle: String(localized: "Set key"),
            replaceTitle: String(localized: "Replace"),
            removeTitle: String(localized: "Remove"),
            notice: model.notice(row).map(Self.notice),
            set: { model.begin(row) },
            remove: { model.pendingRemoval = row }
        )
    }

    private static func notice(_ notice: BotKeysModel.Notice) -> SettingsNotice {
        switch notice {
        case .working(let text), .saved(let text): .info(text)
        case .failed(let text): .failure(text)
        }
    }

    private func entrySheet(_ row: BotKeyRow) -> some View {
        SecretEntryView(
            connectorName: row.label,
            accountLabel: displayName,
            purpose: String(localized: "Paste the key for \(row.name). It is saved for \(displayName) only and can't be read back."),
            fieldLabel: row.name,
            state: entryState,
            identifiers: SecretEntryIdentifiers(
                field: "bot-key-field", submit: "bot-key-save-button",
                cancel: "bot-key-cancel-button", status: "bot-key-status"
            ),
            onSubmit: { value in Task { await model.submit(value) } },
            onCancel: { model.cancel() }
        )
        .secretEntrySheet()
    }

    private var entryState: SecretEntryState {
        switch model.entryState {
        case .idle: .idle
        case .submitting: .submitting
        case .failed(let text): .failure(text)
        }
    }
}
