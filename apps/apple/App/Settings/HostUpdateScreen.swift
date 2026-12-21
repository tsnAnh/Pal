import PalBotProfile
import PalDesign
import SwiftUI

struct HostUpdateScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: HostUpdateModel

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        let connection = hub.connection
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        _model = LazyState { HostUpdateModel(client: HostUpdateClient(gateway: gateway), surfaces: connection.surfaces) }
    }

    var body: some View {
        SettingsPage(title: "Update", identifier: "hostUpdateScreen", back: back) {
            hero
            SettingsCard(identifier: "hostUpdateActionCard") {
                SettingsTileRow(
                    title: model.checking ? String(localized: "Checking…") : String(localized: "Check for updates"),
                    symbol: "arrow.down.circle",
                    accessory: model.checking ? .spinner : .none,
                    identifier: "hostUpdateCheckRow",
                    action: { Task { await model.refreshCheck() } }
                )
                .disabled(model.checking || model.isUpdating)
                if let link = model.check?.releaseNotesURL {
                    SettingsRow.external("What's new", accessibilityIdentifier: "hostUpdateNotesRow") { ExternalLink.open(link) }
                }
            }
            SettingsFootnote(footnote, identifier: "hostUpdateFootnote")
        }
        .iOSOnly { $0.sheetBottomAction(keyboardUp: false) { updateBarButton } }
        .task { await model.load() }
        .refreshable { await model.refreshCheck() }
        .macConfirm(isPresented: $model.confirmingTurns) {
            MacDialogContent(
                String(localized: "A chat is running"),
                message: String(localized: "Updating restarts Pal and interrupts the chat."),
                actions: [
                    MacDialogAction("Update anyway", role: .destructive) { Task { await model.start(confirmTurns: true) } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
        .macSheet(isPresented: $model.showingProgress, onDismiss: { model.dismissProgress() }, size: .compact, content: {
            HostUpdateProgressSheet(model: model) { model.showingProgress = false }
                .palEscapePolicy(EscapePolicy(blocking: .inFlight, when: model.isUpdating))
        })
    }

    private var canUpdate: Bool { model.check?.canUpdate == true }

    private var hero: some View {
        SettingsHeroLayout {
            SettingsHeroLabel(text: String(localized: "Version"))
            if let version = model.check?.version {
                SettingsHeroValue(text: version, identifier: "hostUpdateVersion")
                SettingsHeroHeadline(text: statusText, identifier: "hostUpdateStatus")
                if let detail = updateSubtitle { SettingsHeroDetail(text: detail, identifier: "hostUpdateChanges") }
            } else if model.checkFailed {
                SettingsHeroHeadline(text: statusText, identifier: "hostUpdateStatus")
            } else {
                SettingsSkeleton(width: 160, height: 46).padding(.vertical, 4)
                SettingsSkeleton(width: 120, height: 18)
            }
            if canUpdate, SettingsHeroMetrics.isMac {
                SettingsHeroButtons {
                    Button("Update") { Task { await model.requestUpdate() } }
                        .glassButtonStyle(prominent: true)
                        .disabled(model.isUpdating)
                        .accessibilityIdentifier("hostUpdateApplyRow")
                }
            }
        }
    }

    @ViewBuilder
    private var updateBarButton: some View {
        if canUpdate {
            SheetBottomButton(
                String(localized: "Update"), isBusy: model.isUpdating, isEnabled: !model.isUpdating,
                accessibilityIdentifier: "hostUpdateApplyRow",
                action: { Task { await model.requestUpdate() } }
            )
        }
    }

    private var statusText: String {
        guard let check = model.check else { return model.checkFailed ? String(localized: "Unavailable") : " " }
        return switch check.status {
        case .upToDate: String(localized: "Up to date")
        case .updateAvailable: String(localized: "Update available")
        case .unknown: check.offline ? String(localized: "Offline") : String(localized: "Unknown")
        }
    }

    private var updateSubtitle: String? {
        guard let behind = model.check?.commitsBehind, behind > 0 else { return nil }
        return behind == 1 ? String(localized: "1 change waiting") : String(localized: "\(behind) changes waiting")
    }

    private var footnote: String {
        if let notice = model.notice { return notice }
        if model.checkFailed { return "Couldn't reach Pal. Pull to refresh." }
        if model.check?.offline == true { return "The computer Pal runs on can't reach the internet." }
        if model.check?.hardBlockers.contains(.dirtyInstall) == true {
            return "This copy of Pal has local changes, so it can't update itself."
        }
        return "Updating restarts Pal on the computer you're connected to."
    }
}

private struct HostUpdateProgressSheet: View {
    let model: HostUpdateModel
    let close: () -> Void

    var body: some View {
        VStack(spacing: 16) {
            Text("Updating Pal")
                .hermesText(.sheetTitle)
                .foregroundStyle(PalTokens.textPrimary)
            content
        }
        .frame(maxWidth: .infinity)
        .padding(24)
        .background(PalTokens.elevated)
        .macOnly { $0.overlay(alignment: .topLeading) { macClose } }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("hostUpdateSheet")
        .iOSOnly { $0.presentationDetents([.medium, .large]) }
    }

    private var macClose: some View {
        SheetGlassButton(escapes: false, accessibilityIdentifier: "hostUpdateSheetClose", action: close)
            .disabled(model.isUpdating)
            .padding(.top, PalMetrics.macPanelCloseTopInset)
            .padding(.leading, PalMetrics.macPanelCloseLeadingInset)
    }

    @ViewBuilder
    private var content: some View {
        switch model.progress {
        case .running(let phase, let tail)?:
            working(phase: phase, tail: tail, message: nil)
        case .gatewayRestarting(let phase, let tail)?:
            working(phase: phase, tail: tail, message: "Updating… Pal is restarting")
        case .succeeded(let version)?:
            message("Pal is now on version \(version).")
            closeButton("Done", prominent: true)
        case .failed(let failure, let tail)?:
            message(HostUpdateModel.failureText(failure))
            tailView(tail)
            closeButton("Close")
        case .didNotComeBack(let phase)?:
            message("Pal didn't come back after restarting. Check the computer Pal runs on, then try again.")
            if let phase { message("Last step: \(HostUpdateModel.phaseTitle(phase)).") }
            closeButton("Close")
        case nil:
            ProgressView().accessibilityIdentifier("hostUpdateStarting")
        }
    }

    private func working(phase: HostUpdatePhase?, tail: [String], message text: String?) -> some View {
        VStack(spacing: 12) {
            ProgressView().accessibilityIdentifier("hostUpdateWorking")
            message(text ?? phase.map(HostUpdateModel.phaseTitle) ?? "Getting ready")
            tailView(tail)
        }
    }

    @ViewBuilder
    private func tailView(_ tail: [String]) -> some View {
        if !tail.isEmpty {
            ScrollView {
                Text(tail.suffix(12).joined(separator: "\n"))
                    .font(.caption.monospaced())
                    .foregroundStyle(PalTokens.textSecondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .textSelection(.enabled)
            }
            .frame(maxHeight: 160)
            .accessibilityIdentifier("hostUpdateTail")
        }
    }

    private func message(_ text: String) -> some View {
        Text(text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(PalTokens.textSecondary)
            .multilineTextAlignment(.center)
    }

    private func closeButton(_ title: String, prominent: Bool = false) -> some View {
        Button(title, action: close)
            .glassButtonStyle(prominent: prominent)
            .accessibilityIdentifier("hostUpdateClose")
    }
}
