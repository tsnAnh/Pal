import PalDesign
import PalSettings
import SwiftUI

struct UsageAccountCard: View {
    let account: UsageAccount
    let now: Date

    var body: some View {
        SettingsCard(identifier: "usageCard-\(account.id)") {
            VStack(alignment: .leading, spacing: 14) {
                header
                meters
                details
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .padding(.vertical, SettingsSurface.rowVerticalPadding + 2)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            ProviderLogo.tile(for: account.provider, name: account.providerTitle)
            VStack(alignment: .leading, spacing: 1) {
                Text(account.title)
                    .hermesText(.rowTitle)
                    .fontWeight(.semibold)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                if let label = account.accountLabel {
                    Text(label)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(PalTokens.textSecondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("usageCaption-\(account.id)")
            Spacer(minLength: 8)
            if let badge = account.badge {
                PalTag(Self.text(for: badge), tone: badge == .limitReached ? .bad : .neutral)
            }
        }
    }

    @ViewBuilder
    private var meters: some View {
        if account.meters.count > 1 {
            SettingsCardGrid(items: account.meters) { UsageMeterRow(meter: $0, now: now) }
        } else {
            ForEach(account.meters) { UsageMeterRow(meter: $0, now: now) }
        }
    }

    @ViewBuilder
    private var details: some View {
        if account.hasNoLimits {
            UsageDetailRow(
                title: String(localized: "No usage limits"), subtitle: String(localized: "This account is billed by usage."),
                identifier: "usageNoLimits-\(account.id)"
            )
        }
        if let spend = account.spend {
            UsageDetailRow(
                title: spend.title, subtitle: spend.detailText, value: spend.valueText(), identifier: "usageSpend-\(account.id)"
            )
        }
        if let note = account.note {
            UsageDetailRow(title: note, identifier: "usageNote-\(account.id)")
        }
        if account.meters.isEmpty, account.spend == nil, account.note == nil, !account.hasNoLimits {
            UsageDetailRow(title: String(localized: "Usage is not available yet."), identifier: "usageNone-\(account.id)")
        }
    }

    private static func text(for badge: UsageAccount.Badge) -> String {
        switch badge {
        case .subscription: String(localized: "Subscription")
        case .limitReached: String(localized: "Limit reached")
        case .billedByUsage: String(localized: "Billed by usage")
        }
    }
}

struct UsageMeterRow: View {
    let meter: UsageMeter
    let now: Date

    private var reset: String? { meter.resetText(now: now) }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(meter.displayTitle())
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Spacer(minLength: 8)
                Text(meter.percentText)
                    .hermesText(.rowTitle)
                    .fontWeight(.semibold)
                    .foregroundStyle(PalTokens.textPrimary)
            }
            PalMeterBar(fraction: meter.fraction, tone: meter.isExhausted ? .bad : .warning, height: 6)
            if let reset {
                Text(reset)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(meter.displayTitle()))
        .accessibilityValue(Text([meter.percentText, reset].compactMap { $0 }.joined(separator: ", ")))
        .accessibilityIdentifier("usageMeter-\(meter.id)")
    }
}

struct UsageDetailRow: View {
    let title: String
    var subtitle: String?
    var value: String?
    let identifier: String

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                if let value {
                    Spacer(minLength: 8)
                    Text(value)
                        .hermesText(.rowTitle)
                        .fontWeight(.semibold)
                        .foregroundStyle(PalTokens.textPrimary)
                }
            }
            if let subtitle {
                Text(subtitle)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(identifier)
    }
}
