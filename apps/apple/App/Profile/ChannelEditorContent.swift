import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct ChannelEditorContent: View {
    let model: ChannelSettingsModel

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if let detail = model.detail {
            fields(detail)
                .id(detail.scope)
                .environment(\.groupedCardDividers, true)
                .disabled(model.isSaving)
        } else if model.selection == nil {
            Text("Choose a channel")
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.sectionCaption))
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset)
                .padding(.top, PalMetrics.cardGap)
                .accessibilityIdentifier("channelEditorEmpty")
        } else if model.notice != .loadFailed {
            DelayedProgressView().accessibilityIdentifier("channelEditorLoading")
        }
    }

    private func fields(_ detail: ChannelSettingsWire) -> some View {
        VStack(spacing: 0) {
            #if os(macOS)
            header(detail.scope)
            #endif
            GroupedCard(accessibilityIdentifier: "channelActivityCard") {
                ChannelFieldRow(model: model, field: .enabled, title: String(localized: "Enabled")) {
                    Toggle(String(localized: "Enabled"), isOn: enabledBinding(detail))
                        .labelsHidden()
                        .palSwitch()
                        .accessibilityIdentifier("channelEnabled")
                }
                ChannelFieldRow(model: model, field: .mode, title: String(localized: "Replies when")) {
                    Picker(String(localized: "Replies when"), selection: modeBinding(detail)) {
                        Text("Only when tagged").tag(ChannelReplyMode.mention)
                        Text("Every message").tag(ChannelReplyMode.free)
                    }
                    .labelsHidden()
                    .pickerStyle(.menu)
                    .accessibilityIdentifier("channelMode")
                }
            }
            .padding(.top, PalMetrics.cardGap)
            GroupedCard(accessibilityIdentifier: "channelWorkCard") {
                ChannelTextRow(
                    model: model, field: .instructions, title: String(localized: "Instructions"), prompt: String(localized: "None"),
                    own: detail.settings.instructions ?? "", inherited: detail.effective.values.instructions ?? "", multiline: true
                ) { await model.setInstructions($0) }
                ChannelTextRow(
                    model: model, field: .model, title: String(localized: "Model"), prompt: String(localized: "The bot's own model"),
                    own: detail.settings.model ?? "", inherited: detail.effective.values.model ?? ""
                ) { await model.setModel($0) }
                ChannelTextRow(
                    model: model, field: .skills, title: String(localized: "Skills"), prompt: String(localized: "None"),
                    own: (detail.settings.skills ?? []).joined(separator: ", "),
                    inherited: (detail.effective.values.skills ?? []).joined(separator: ", ")
                ) { await model.setSkills($0) }
            }
            .padding(.top, PalMetrics.cardGap)
        }
    }

    #if os(macOS)
    private func header(_ scope: ChannelScopeWire) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(model.title(of: scope))
                .hermesText(.sheetTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .accessibilityIdentifier("channelEditorTitle")
            Text(model.subtitle(of: scope))
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.sectionCaption))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset)
        .padding(.top, PalMetrics.cardGap)
    }
    #endif

    private func enabledBinding(_ detail: ChannelSettingsWire) -> Binding<Bool> {
        Binding(
            get: { detail.effective.values.enabled ?? true },
            set: { value in Task { await model.setEnabled(value) } }
        )
    }

    private func modeBinding(_ detail: ChannelSettingsWire) -> Binding<ChannelReplyMode> {
        Binding(
            get: { detail.effective.values.mode ?? .mention },
            set: { value in Task { await model.setMode(value) } }
        )
    }
}

struct ChannelFieldRow<Control: View>: View {
    let model: ChannelSettingsModel
    let field: ChannelField
    let title: String
    @ViewBuilder let control: () -> Control

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 12) {
                Text(title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .frame(maxWidth: .infinity, alignment: .leading)
                control()
            }
            ChannelCaptionLine(model: model, field: field)
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, 10)
        .frame(minHeight: PalMetrics.rowMinimumHeight)
    }
}

struct ChannelTextRow: View {
    let model: ChannelSettingsModel
    let field: ChannelField
    let title: String
    let prompt: String
    let own: String
    let inherited: String
    var multiline = false
    let commit: (String) async -> Void

    @State private var draft = ""

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .hermesText(.rowTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
            PalTextField(title, text: $draft, prompt: Text(inherited.isEmpty ? prompt : inherited), axis: multiline ? .vertical : nil)
                .lineLimit(multiline ? 1...6 : 1...1)
                .neverAutocapitalized()
                .autocorrectionDisabled()
                .accessibilityLabel(Text(title))
                .accessibilityIdentifier("channelField-\(field.rawValue)")
                .onSubmit { Task { await commit(draft) } }
            HStack(spacing: 12) {
                ChannelCaptionLine(model: model, field: field)
                Spacer(minLength: 0)
                if draft.trimmingCharacters(in: .whitespacesAndNewlines) != own {
                    Button("Save") { Task { await commit(draft) } }
                        .glassButtonStyle()
                        .accessibilityIdentifier("channelSave-\(field.rawValue)")
                }
            }
        }
        .padding(.horizontal, PalMetrics.rowInset)
        .padding(.vertical, 10)
        .onChange(of: own, initial: true) { _, value in draft = value }
    }
}

struct ChannelCaptionLine: View {
    let model: ChannelSettingsModel
    let field: ChannelField

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if let caption = model.caption(field) {
            HStack(spacing: 8) {
                Text(caption.text)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(caption.isOwn ? theme.palette.accentBlue : theme.palette.sectionCaption))
                    .accessibilityIdentifier("channelCaption-\(field.rawValue)")
                if model.canGoBackToDefault(field) {
                    Button(String(localized: "Back to default")) { Task { await model.backToDefault(field) } }
                        .glassButtonStyle()
                        .hermesText(.rowSubtitle)
                        .accessibilityIdentifier("channelReset-\(field.rawValue)")
                }
            }
        }
    }
}
