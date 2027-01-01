import PalDesign
import PalProtocol
import PalSettings
import SwiftUI

enum StorageMetrics {
    static let barHeight: CGFloat = SettingsHeroMetrics.isMac ? 8 : 10
    static let meterHeight: CGFloat = 6
    static let meterWidth: CGFloat = 56
    static let botHeroAvatar: CGFloat = 56
    static let botHeroMeterWidth: CGFloat = 200
    static let nearLimit = 0.8
}

struct StorageSection<Content: View>: View {
    let title: String
    let identifier: String
    @ViewBuilder let content: Content

    init(_ title: String, identifier: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.identifier = identifier
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SettingsCaption(title, identifier: identifier)
            content
        }
    }
}

struct StorageHero: View {
    let model: StorageModel
    let usage: SettingsWire.StorageUsage
    let clean: () -> Void

    private var level: StorageOverview.Level { StorageOverview(usage).level }

    var body: some View {
        SettingsHeroLayout {
            SettingsHeroLabel(text: String(localized: "Free space"))
            SettingsHeroValue(text: StorageSize.text(usage.freeBytes), identifier: "storageFree")
            SettingsHeroHeadline(text: StorageCopy.headline(level), identifier: "storageLevel")
            SettingsHeroDetail(text: StorageCopy.detail(model, usage, level: level), identifier: "storageDetail")
            if SettingsHeroMetrics.isMac {
                SettingsHeroButtons {
                    Button(action: clean) {
                        HStack(spacing: 6) {
                            if model.isCleaning { ProgressView().controlSize(.small) }
                            Text(StorageCopy.cleanTitle(model))
                        }
                    }
                    .glassButtonStyle(prominent: true)
                    .controlSize(.large)
                    .disabled(!model.canClean)
                    .accessibilityIdentifier("storageCleanButton")
                }
            }
        }
    }
}

struct StorageSkeleton: View {
    let isMeasuring: Bool

    var body: some View {
        SettingsHeroLayout {
            SettingsHeroLabel(text: String(localized: "Free space"))
            SettingsSkeleton(width: 160, height: 46).padding(.vertical, 4)
            SettingsSkeleton(width: 120, height: 18)
            if isMeasuring {
                SettingsHeroDetail(
                    text: String(localized: "Measuring space for the first time. This can take a few minutes."), identifier: "storageMeasuring"
                )
                .padding(.top, 8)
            }
        }
        .accessibilityIdentifier("storageLoading")
    }
}

struct StorageBreakdownCard: View {
    let usage: SettingsWire.StorageUsage

    private struct Part: Identifiable {
        let id: String
        let bytes: Int64
        let color: Color
    }

    private var parts: [Part] {
        let overview = StorageOverview(usage)
        return [
            Part(id: StorageCopy.bots, bytes: overview.bots, color: PalTokens.toggleOn),
            Part(id: String(localized: "Shared"), bytes: overview.shared, color: PalTokens.toggleOn.opacity(0.5)),
            Part(id: String(localized: "Everything else"), bytes: overview.other, color: PalTokens.textTertiary),
        ]
    }

    var body: some View {
        SettingsCard(identifier: "storageBreakdownCard") {
            VStack(alignment: .leading, spacing: 12) {
                bar
                WrappingRow(spacing: 16, lineSpacing: 4) {
                    ForEach(parts) { part in
                        HStack(spacing: 6) {
                            Circle().fill(part.color).frame(width: 8, height: 8).accessibilityHidden(true)
                            Text("\(part.id) \(StorageSize.text(part.bytes))")
                                .hermesText(.rowSubtitle)
                                .foregroundStyle(PalTokens.textSecondary)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .padding(.vertical, SettingsHeroMetrics.isMac ? 10 : 18)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var bar: some View {
        GeometryReader { proxy in
            HStack(spacing: 2) {
                ForEach(parts) { part in
                    Rectangle()
                        .fill(part.color)
                        .frame(width: max(0, proxy.size.width * CGFloat(part.bytes) / CGFloat(max(1, usage.totalBytes)) - 2))
                }
            }
            .frame(width: proxy.size.width, alignment: .leading)
        }
        .frame(height: StorageMetrics.barHeight)
        .background(PalTokens.control)
        .clipShape(Capsule())
        .accessibilityHidden(true)
    }
}

struct WrappingRow: Layout {
    let spacing: CGFloat
    let lineSpacing: CGFloat

    private func arrange(_ subviews: Subviews, width: CGFloat) -> (points: [CGPoint], size: CGSize) {
        var points: [CGPoint] = []
        var origin = CGPoint.zero
        var line: CGFloat = 0
        var widest: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if origin.x > 0, origin.x + size.width > width {
                origin = CGPoint(x: 0, y: origin.y + line + lineSpacing)
                line = 0
            }
            points.append(origin)
            widest = max(widest, origin.x + size.width)
            origin.x += size.width + spacing
            line = max(line, size.height)
        }
        return (points, CGSize(width: widest, height: origin.y + line))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        arrange(subviews, width: proposal.width ?? .infinity).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (view, point) in zip(subviews, arrange(subviews, width: bounds.width).points) {
            view.place(at: CGPoint(x: bounds.minX + point.x, y: bounds.minY + point.y), proposal: .unspecified)
        }
    }
}

extension SettingsWire.StorageBot {
    var fraction: Double { limitBytes > 0 ? Double(bytes) / Double(limitBytes) : 0 }

    var tone: PalTone { overLimit ? .bad : (fraction >= StorageMetrics.nearLimit ? .warning : .neutral) }

    @MainActor
    var usedText: String {
        guard measured else { return String(localized: "Not measured yet") }
        guard limitBytes > 0 else { return StorageSize.text(bytes) }
        return String(localized: "\(StorageSize.text(bytes)) of \(StorageSize.text(limitBytes))")
    }
}

extension SettingsWire.StorageType {
    @MainActor
    var reason: String {
        if canClean { return String(localized: "Can be cleaned up") }
        return kind == "irreplaceable" ? String(localized: "Always kept") : whyKept
    }
}

struct StorageBotRow: View {
    let bot: SettingsWire.StorageBot
    let row: BotRow?
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            SettingsBotRowLayout(spec: row?.spec ?? BotAvatarSpec(name: bot.profile, meta: BotAvatarMeta())) {
                Text(row?.displayName ?? bot.profile)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Text(bot.usedText)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .lineLimit(1)
            } trailing: {
                if bot.overLimit {
                    PalTag(String(localized: "Over limit"), tone: .bad).fixedSize()
                } else if bot.measured, bot.limitBytes > 0 {
                    PalMeterBar(fraction: bot.fraction, tone: bot.tone, height: StorageMetrics.meterHeight)
                        .frame(width: StorageMetrics.meterWidth)
                }
                PalIcon("chevron.right", ink: .tertiary)
                    .font(.ramp(iOS: .subheadline, mac: .caption))
                    .accessibilityHidden(true)
            }
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("storageBot-\(bot.profile)")
    }
}

private struct SettingsBotRowLayout<Labels: View, Trailing: View>: View {
    let spec: BotAvatarSpec
    @ViewBuilder let labels: Labels
    @ViewBuilder let trailing: Trailing

    var body: some View {
        HStack(spacing: SettingsRowMetrics.spacing) {
            BotAvatarView(spec: spec, size: SettingsRowMetrics.tile, animated: false)
                .frame(width: SettingsRowMetrics.tile, height: SettingsRowMetrics.tile)
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) { labels }
                .frame(maxWidth: .infinity, alignment: .leading)
            trailing
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, SettingsHeroMetrics.isMac ? 8 : SettingsSurface.rowVerticalPadding)
        .frame(minHeight: SettingsSurface.rowMinHeight)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

struct StorageTypesCard: View {
    let types: [SettingsWire.StorageType]
    var showsReasons = false
    let identifier: String

    var body: some View {
        SettingsRowGroup(identifier: identifier) {
            ForEach(types) { type in
                SettingsValueRow(
                    type.title, value: StorageSize.text(type.bytes), subtitle: showsReasons ? type.reason : nil,
                    identifier: "\(identifier)-\(type.key)"
                )
            }
        }
    }
}
