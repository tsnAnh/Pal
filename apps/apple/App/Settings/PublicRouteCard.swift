import PalBotProfile
import PalDesign
import SwiftUI

struct PublicRouteCard: View {
    let route: WebhookRoute
    let model: WebhookRoutesModel
    let remove: () -> Void

    @State private var copied = false

    private var probing: Bool { model.probes[route.name] == .running }

    var body: some View {
        SettingsCard(identifier: "publicRoute-\(route.name)") {
            VStack(alignment: .leading, spacing: 12) {
                header
                actions
                probeResult
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 12) {
            logo
            VStack(alignment: .leading, spacing: 2) {
                Text(route.name)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                    .accessibilityIdentifier("publicRouteSummary-\(route.name)")
                Text(route.publicURL?.absoluteString ?? String(localized: "No public address"))
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .textSelection(.enabled)
                Text(events)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            SettingsTag(
                text: route.isEnabled ? String(localized: "On") : String(localized: "Off"),
                tone: route.isEnabled ? .good : .quiet
            )
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var logo: some View {
        let asset = ConnectorLogo.assetName(route.name.lowercased())
        if ConnectorLogoCache.shared.hasImage(named: asset) {
            BrandLogoTile(asset: asset, monogram: "")
        } else {
            BrandLogoTile(symbol: "globe")
        }
    }

    private var events: String {
        route.events.isEmpty ? String(localized: "All events") : route.events.joined(separator: ", ")
    }

    private var actions: some View {
        HStack(spacing: 8) {
            Button { copy() } label: {
                Text(copied ? "Copied" : "Copy address")
            }
            .glassButtonStyle()
            .disabled(route.publicURL == nil)
            .accessibilityIdentifier("publicRouteCopy-\(route.name)")
            Button { Task { await model.probe(route.name) } } label: {
                HStack(spacing: 6) {
                    if probing { ProgressView().controlSize(.small) }
                    Text(probing ? "Checking…" : "Check")
                }
            }
            .glassButtonStyle(prominent: true)
            .disabled(probing)
            .accessibilityIdentifier("publicRouteProbe-\(route.name)")
            Button("Remove", action: remove)
                .glassButtonStyle()
                .accessibilityIdentifier("publicRouteRemove-\(route.name)")
        }
        .buttonBorderShape(.capsule)
    }

    @ViewBuilder
    private var probeResult: some View {
        switch model.probes[route.name] {
        case .finished(let probe)?: PublicProbeResultView(probe: probe, identifier: route.name)
        case .failed?:
            Text("We couldn't run the check. Please try again.")
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textSecondary)
                .accessibilityIdentifier("publicRouteProbeFailed-\(route.name)")
        case .running?, nil: EmptyView()
        }
    }

    private func copy() {
        guard let url = route.publicURL else { return }
        Pasteboard.string = url.absoluteString
        copied = true
    }
}

private struct PublicProbeResultView: View {
    let probe: WebhookProbe
    let identifier: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                PalIcon(symbol, ink: .custom(tone.color))
                    .accessibilityHidden(true)
                Text(probe.diagnosis.headline)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
            }
            if !probe.diagnosis.message.isEmpty {
                line(probe.diagnosis.message)
            }
            line(String(localized: "On your computer: \(probe.local.summary)"))
            line(String(localized: "Public address: \(probe.publicHop.summary)"))
            tags
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("publicRouteProbeResult-\(identifier)")
    }

    @ViewBuilder
    private var tags: some View {
        if probe.resolves != nil || probe.certificateExpiresAt != nil {
            HStack(spacing: 6) {
                if let resolves = probe.resolves {
                    SettingsTag(
                        text: resolves ? String(localized: "The address resolves.") : String(localized: "The address doesn't resolve."),
                        tone: resolves ? .good : .critical
                    )
                }
                if let expires = probe.certificateExpiresAt {
                    SettingsTag(text: String(localized: "Certificate valid until \(expires)"), tone: .good)
                }
            }
        }
    }

    private func line(_ text: String) -> some View {
        Text(text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(PalTokens.textSecondary)
    }

    private var symbol: String {
        switch probe.diagnosis.severity {
        case .good: "checkmark.circle.fill"
        case .warning: "exclamationmark.triangle.fill"
        case .failure: "xmark.octagon.fill"
        case .neutral: "info.circle.fill"
        }
    }

    private var tone: SettingsTone {
        switch probe.diagnosis.severity {
        case .good: .good
        case .warning: .warning
        case .failure: .critical
        case .neutral: .quiet
        }
    }
}
