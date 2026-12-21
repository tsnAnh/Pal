import PalDesign
import PalSettings
import SwiftUI

struct ComputerMonitor: View {
    let isCritical: Bool

    @ScaledMetric(relativeTo: .body) private var width: CGFloat = 150
    @ScaledMetric(relativeTo: .body) private var height: CGFloat = 96

    private var frameColor: Color { isCritical ? PalTone.bad.solid : PalTokens.borderStrong }

    var body: some View {
        VStack(spacing: 0) {
            RoundedRectangle(cornerRadius: height * 0.12, style: .continuous)
                .fill(PalTokens.elevated)
                .overlay {
                    RoundedRectangle(cornerRadius: height * 0.12, style: .continuous).strokeBorder(frameColor, lineWidth: 3)
                }
                .overlay {
                    PalIcon("display", ink: isCritical ? .destructive : .secondary)
                        .font(.title2.weight(.light))
                }
                .frame(width: width, height: height)
            MonitorStand()
                .fill(PalTokens.control)
                .frame(width: width * 0.3, height: height * 0.125)
        }
        .accessibilityHidden(true)
    }
}

private struct MonitorStand: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: rect.minX + rect.width * 0.18, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX - rect.width * 0.18, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.maxY))
        path.closeSubpath()
        return path
    }
}

struct ComputerHeroCard: View {
    let line: String
    let isCritical: Bool

    private var hero: some View {
        VStack(spacing: 14) {
            ComputerMonitor(isCritical: isCritical)
            Text(line)
                .font(.headline)
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 300)
                .accessibilityIdentifier("botComputerFootnote")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    var body: some View {
        #if os(macOS)
        SettingsCard(identifier: "botComputerHeroCard") { hero.padding(.vertical, 14).padding(.horizontal, 12) }
        #else
        hero
        #endif
    }
}

struct ComputerDiskCard: View {
    let state: Loadable<ComputerSummary>

    var body: some View {
        SettingsCard(identifier: "botComputerDiskCard") {
            VStack(alignment: .leading, spacing: 9) {
                switch state {
                case .loading: loading
                case .loaded(let summary): loaded(summary)
                case .failed(let message): failed(message)
                }
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .padding(.vertical, SettingsSurface.rowVerticalPadding)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("botComputerDisk")
        }
    }

    private func header(_ value: some View) -> some View {
        HStack {
            Text("Disk space").hermesText(.rowTitle).foregroundStyle(PalTokens.textPrimary)
            Spacer(minLength: 8)
            value
        }
    }

    private var loading: some View {
        VStack(alignment: .leading, spacing: 9) {
            header(Capsule().fill(PalTokens.control).frame(width: 60, height: 14))
            PalMeterBar(fraction: 0, tone: .neutral)
        }
    }

    private func failed(_ message: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            header(Text("Unavailable").hermesText(.rowValue).foregroundStyle(PalTokens.textSecondary))
            Text(message).hermesText(.rowSubtitle).foregroundStyle(PalTone.bad.softText).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func loaded(_ summary: ComputerSummary) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            header(Text(summary.disk.levelTitle).hermesText(.rowValue).fontWeight(.semibold).foregroundStyle(summary.disk.levelColor))
            if let space = summary.space {
                PalMeterBar(fraction: space.usedFraction, tone: summary.disk.tone)
                Text(space.freeText()).hermesText(.rowSubtitle).foregroundStyle(PalTokens.textSecondary)
            }
        }
    }
}

struct ComputerResetCard: View {
    let isResetting: Bool
    let reset: () -> Void

    @Environment(\.hermesTheme) private var theme

    private func label(titleColor: Color) -> some View {
        HStack(spacing: 12) {
            PalIconTile("arrow.counterclockwise", tone: .bad)
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text("Reset Computer").hermesText(.rowTitle).foregroundStyle(titleColor)
                Text("Rebuild from your last saved snapshot. Very recent changes may be lost.")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, SettingsSurface.rowVerticalPadding)
    }

    var body: some View {
        SettingsCard(identifier: "botComputerResetCard") {
            #if os(macOS)
            HStack(spacing: 8) {
                label(titleColor: PalTokens.textPrimary)
                resetButton.padding(.trailing, SettingsSurface.rowInset)
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("botComputerResetRow")
            #else
            Button(action: reset) {
                label(titleColor: Color(theme.palette.destructive))
                    .overlay(alignment: .trailing) {
                        if isResetting { ProgressView().padding(.trailing, SettingsSurface.rowInset) }
                    }
            }
            .buttonStyle(.plain)
            .disabled(isResetting)
            .opacity(isResetting ? 0.5 : 1)
            .accessibilityIdentifier("botComputerResetRow")
            #endif
        }
    }

    #if os(macOS)
    private var resetButton: some View {
        Button(action: reset) {
            HStack(spacing: 6) {
                if isResetting { ProgressView().controlSize(.small) }
                Text("Reset")
            }
            .foregroundStyle(PalTone.bad.softText)
        }
        .glassButtonStyle()
        .disabled(isResetting)
        .accessibilityIdentifier("botComputerResetButton")
    }
    #endif
}
