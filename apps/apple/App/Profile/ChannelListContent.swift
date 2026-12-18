import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct ChannelListContent: View {
    let model: ChannelSettingsModel

    var body: some View {
        VStack(spacing: 0) {
            ForEach(model.platforms, id: \.self) { platform in
                SectionCaption(ChannelSettingsModel.displayName(platform), accessibilityIdentifier: "channelsCaption-\(platform.rawValue)")
                    .padding(.top, PalMetrics.cardGap)
                    .padding(.bottom, PalMetrics.captionToCardGap)
                GroupedCard(accessibilityIdentifier: "channelsCard-\(platform.rawValue)") {
                    ChannelListRow(
                        model: model, scope: .defaults(platform), title: String(localized: "Defaults"), glyph: .symbol("slider.horizontal.3")
                    )
                    ForEach(model.spaces(for: platform)) { space in
                        ChannelListRow(
                            model: model, scope: .space(platform, space.spaceId), title: space.name,
                            subtitle: String(localized: "All channels"), glyph: .symbol("square.grid.2x2")
                        )
                        ForEach(space.channels) { channel in
                            ChannelListRow(
                                model: model, scope: .channel(platform, space.spaceId, channel.id), title: channel.name,
                                glyph: Self.glyph(for: channel), channel: channel
                            )
                        }
                    }
                }
            }
        }
        .environment(\.groupedCardDividers, true)
    }

    private static func glyph(for channel: ChannelWire) -> ChannelListRow.Glyph {
        switch channel.kind {
        case "private": .symbol("lock")
        case "dm": .symbol("envelope")
        default: .hash
        }
    }
}

struct ChannelListRow: View {
    enum Glyph {
        case hash
        case symbol(String)
    }

    let model: ChannelSettingsModel
    let scope: ChannelScopeWire
    let title: String
    var subtitle: String?
    let glyph: Glyph
    var channel: ChannelWire?

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Button {
            Task { await model.select(scope) }
        } label: {
            HStack(spacing: 10) {
                glyphView.frame(width: 20)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .hermesText(.rowTitle)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                        .lineLimit(1)
                    if let subtitle {
                        Text(subtitle)
                            .hermesText(.rowSubtitle)
                            .foregroundStyle(Color(theme.palette.textSecondary))
                            .lineLimit(1)
                    }
                }
                Spacer(minLength: 0)
                if let channel, channel.enabled {
                    Text(Self.modeText(channel.mode))
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .lineLimit(1)
                }
                if let channel {
                    Circle()
                        .fill(channel.enabled ? Color.green : Color(theme.palette.textTertiary))
                        .frame(width: 8, height: 8)
                        .accessibilityHidden(true)
                }
                #if os(iOS)
                PalIcon("chevron.right", ink: .tertiary).font(.subheadline).accessibilityHidden(true)
                #endif
            }
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .background(isSelected ? Color(theme.palette.separator).opacity(0.6) : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityValue(Text(channel.map { $0.enabled ? String(localized: "On") : String(localized: "Off") } ?? ""))
        .accessibilityIdentifier("channelRow-\(scope.channelId ?? scope.spaceId ?? scope.platform.rawValue)")
    }

    private var isSelected: Bool {
        #if os(macOS)
        model.selection == scope
        #else
        false
        #endif
    }

    @ViewBuilder
    private var glyphView: some View {
        switch glyph {
        case .hash:
            Text("#").hermesText(.rowTitle).foregroundStyle(Color(theme.palette.textTertiary))
        case .symbol(let name):
            PalIcon(name, ink: .secondary).font(.ramp(iOS: .subheadline, mac: .title3, weight: .light))
        }
    }

    static func modeText(_ mode: ChannelReplyMode) -> String {
        switch mode {
        case .mention: String(localized: "Only when tagged")
        case .free: String(localized: "Every message")
        }
    }
}
