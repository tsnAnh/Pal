#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct MacUsageSection: View {
    let hub: SettingsHub

    @LazyState private var model: UsageModel

    init(hub: SettingsHub) {
        self.hub = hub
        _model = LazyState { UsageModel(surfaces: hub.connection.surfaces) }
    }

    var body: some View {
        MacSectionPage(
            section: .usage,
            accessory: {
                Button("Refresh") { Task { await model.refresh(api: hub.api) } }
                    .glassButtonStyle()
                    .disabled(model.isRefreshing)
                    .accessibilityIdentifier("usageRefreshButton")
            },
            content: {
                switch model.state {
                case .loading:
                    MacCard { MacLoading() }
                case .failed(let message):
                    MacFailure(message: message) { Task { await model.refresh(api: hub.api) } }
                case .loaded(let overview):
                    if overview.accounts.isEmpty {
                        MacCard(identifier: "usageEmpty") { MacEmptyRow(text: "No accounts connected yet", identifier: "usageEmptyRow") }
                    } else {
                        ForEach(overview.accounts) { MacUsageAccount(account: $0) }
                    }
                    if let failure = model.refreshFailure { MacFootnote(text: failure, identifier: "usageRefreshFailure") }
                }
            }
        )
        .task { await model.load(api: hub.api) }
    }
}

struct MacUsageAccount: View {
    let account: UsageAccount

    private var caption: String {
        var parts = [account.title]
        if let label = account.accountLabel { parts.append(label) }
        if account.standing == .limited { parts.append(String(localized: "Limit reached")) }
        return parts.joined(separator: " · ")
    }

    var body: some View {
        TimelineView(.everyMinute) { timeline in
            VStack(alignment: .leading, spacing: 0) {
                MacCaption(verbatim: caption).accessibilityIdentifier("usageCaption-\(account.id)")
                VStack(spacing: 12) {
                    ForEach(account.meters) { meter in
                        MacMeterCard(meter: meter, resetText: meter.resetText(now: timeline.date))
                    }
                    if account.hasNoLimits || account.spend != nil || account.note != nil || account.meters.isEmpty {
                        MacCard(identifier: "usageCard-\(account.id)") {
                            if account.hasNoLimits {
                                MacRow(
                                    title: String(localized: "No usage limits"),
                                    subtitle: String(localized: "This account is billed by usage."),
                                    identifier: "usageNoLimits-\(account.id)"
                                ) { EmptyView() }
                            }
                            if let spend = account.spend {
                                MacRow(title: spend.title, subtitle: spend.detailText, identifier: "usageSpend-\(account.id)") {
                                    Text(spend.valueText()).font(.system(size: 11.5)).foregroundStyle(PalTokens.textSecondary)
                                }
                            }
                            if let note = account.note {
                                MacRow(title: note, identifier: "usageNote-\(account.id)") { EmptyView() }
                            }
                            if account.meters.isEmpty, account.spend == nil, account.note == nil, !account.hasNoLimits {
                                MacRow(title: String(localized: "Usage is not available yet."), identifier: "usageNone-\(account.id)") { EmptyView() }
                            }
                        }
                    }
                }
            }
        }
    }
}

struct MacMeterCard: View {
    let meter: UsageMeter
    let resetText: String?

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        MacCard {
            VStack(alignment: .leading, spacing: 0) {
                Text(meter.title).font(.system(size: 12)).foregroundStyle(PalTokens.textPrimary)
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    Text(meter.percentText).font(.system(size: 20)).foregroundStyle(PalTokens.textPrimary)
                    Text("used").font(.system(size: 11)).foregroundStyle(PalTokens.textSecondary)
                }
                .padding(.top, 10)
                Capsule()
                    .fill(PalTokens.control)
                    .frame(height: 4)
                    .overlay(alignment: .leading) {
                        GeometryReader { proxy in
                            Capsule()
                                .fill(meter.isExhausted ? Color(theme.palette.destructive) : PalTokens.toggleOn)
                                .frame(width: max(4, proxy.size.width * min(1, max(0, meter.fraction))))
                        }
                    }
                    .padding(.top, 10)
                if let resetText {
                    Text(resetText).font(.system(size: 11)).foregroundStyle(PalTokens.textSecondary).padding(.top, 8)
                }
            }
            .padding(.horizontal, 13)
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("usageMeter-\(meter.id)")
        }
    }
}

#endif
