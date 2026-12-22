import PalBotProfile
import PalDesign
import SwiftUI

struct CreateBotSourceCard: View {
    @Bindable var model: CreateBotModel
    @Bindable var importer: TemplateImportModel
    let roster: RosterModel
    let router: AppRouter
    let metrics: BotLookMetrics

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(spacing: 0) {
                CreateBotSourceRow(model: model, roster: roster, metrics: metrics)
                PalHairline(color: PalTokens.divider)
                    .padding(.leading, metrics.rowInset)
                CreateBotImportRow(importer: importer, roster: roster, router: router, metrics: metrics)
            }
            .botLookCard(metrics)
            if importer.phase == .idle, let failure = importer.failure {
                Text(failure.message)
                    .font(metrics.style.captionFont)
                    .foregroundStyle(Color(theme.palette.destructive))
                    .padding(.top, 8)
                    .padding(.leading, 6)
                    .accessibilityIdentifier("createBotImportError")
            }
        }
    }
}

struct CreateBotSourceRow: View {
    @Bindable var model: CreateBotModel
    let roster: RosterModel
    let metrics: BotLookMetrics

    @Environment(\.dynamicTypeSize) private var typeSize

    private struct Source: Identifiable {
        let name: String
        let title: String
        var id: String { name }
    }

    private var sources: [Source] {
        let rows = roster.bots.filter(\.isDefault) + roster.bots.filter { !$0.isDefault }
        var options = rows.map { Source(name: $0.name, title: $0.isDefault ? String(localized: "\($0.displayName) (main bot)") : $0.displayName) }
        if !options.contains(where: { $0.name == CreateBotModel.mainBot }) {
            options.insert(Source(name: CreateBotModel.mainBot, title: String(localized: "Main bot")), at: 0)
        }
        return options
    }

    private var currentTitle: String {
        sources.first { $0.name == model.cloneFrom }?.title ?? String(localized: "Main bot")
    }

    var body: some View {
        let stacked = typeSize.isAccessibilitySize
        let rowLayout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 12))
        return rowLayout {
            Text("Start from")
                .hermesText(.rowTitle)
                .foregroundStyle(PalTokens.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
            if !stacked { Spacer(minLength: 12) }
            Menu {
                Picker("Start from", selection: $model.cloneFrom) {
                    ForEach(sources) { source in Text(source.title).tag(source.name) }
                }
                .pickerStyle(.inline)
                .labelsHidden()
            } label: {
                HStack(spacing: 6) {
                    Text(currentTitle)
                        .font(.ramp(iOS: .subheadline, mac: .body))
                        .foregroundStyle(PalTokens.textTertiary)
                        .lineLimit(stacked ? nil : 1)
                        .truncationMode(.tail)
                        .multilineTextAlignment(stacked ? .leading : .trailing)
                    PalIcon("chevron.up.chevron.down", ink: .tertiary)
                        .font(.caption2.weight(.semibold))
                        .accessibilityHidden(true)
                }
                .frame(maxWidth: stacked ? .infinity : 220, alignment: stacked ? .leading : .trailing)
                .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .disabled(model.isCreating)
            .accessibilityLabel(Text("Start from"))
            .accessibilityValue(Text(currentTitle))
            .accessibilityIdentifier("createBotStartFrom")
        }
        .padding(.horizontal, metrics.rowInset)
        .padding(.vertical, stacked ? 10 : 0)
        .frame(minHeight: metrics.rowHeight)
        .accessibilityElement(children: .contain)
    }
}
