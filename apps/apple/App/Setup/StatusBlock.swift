import PalConnect
import PalDesign
import SwiftUI

enum AppBuild {
    static var label: String? {
        let info = Bundle.main.infoDictionary
        guard let version = info?["CFBundleShortVersionString"] as? String else { return nil }
        guard let build = info?["CFBundleVersion"] as? String else { return version }
        return "\(version) (\(build))"
    }
}

struct StatusBlock: View {
    let status: SetupStatus
    var isBusy = false
    var identifierPrefix = "setupStatus"
    var pinsAction = false
    let perform: () -> Void

    @State private var showsDetails = false

    var body: some View {
        if pinsAction {
            VStack(spacing: 0) {
                MacOverflowScroll { block(showsAction: false) }
                    .frame(maxHeight: .infinity)
                pinnedAction
            }
        } else {
            MacOverflowScroll { block(showsAction: true) }
        }
    }

    private var pinnedAction: some View {
        Button(action: perform) {
            HStack(spacing: 8) {
                if isBusy { ProgressView().controlSize(.small) }
                Text(status.actionTitle)
            }
            .foregroundStyle(PalTokens.inverseText)
            .frame(maxWidth: .infinity, minHeight: 40)
        }
        .glassButtonStyle(prominent: true, tint: PalTokens.inverseFill)
        .buttonBorderShape(.capsule)
        .disabled(isBusy)
        .keyboardShortcut(.defaultAction)
        .accessibilityIdentifier("\(identifierPrefix)Action")
    }

    private func block(showsAction: Bool) -> some View {
        VStack(spacing: 14) {
            PalIcon(status.symbol, ink: .destructive)
                .font(.ramp(iOS: .title2, mac: .largeTitle))
                .frame(width: 54, height: 54)
                .background(PalTokens.control, in: Circle())
                .accessibilityHidden(true)
            Text(status.title)
                .hermesText(.sheetTitle)
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.center)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("\(identifierPrefix)Title")
            Text(status.reason)
                .hermesText(.rowTitle)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("\(identifierPrefix)Reason")
            details
            if showsAction {
                SetupButton(
                    title: status.actionTitle, kind: .primary, isBusy: isBusy, identifier: "\(identifierPrefix)Action", action: perform
                )
            }
            if let link = status.link {
                SetupButton(title: link.label, identifier: "\(identifierPrefix)Link") { ExternalLink.open(link.url) }
            }
        }
        .frame(maxWidth: 420)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, PalMetrics.screenMargin)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("\(identifierPrefix)Block")
    }

    private var details: some View {
        VStack(spacing: 10) {
            Button {
                withAnimation(.snappy) { showsDetails.toggle() }
            } label: {
                HStack(spacing: 5) {
                    Text("Details")
                    PalIcon("chevron.right", ink: .tertiary)
                        .font(.ramp(iOS: .caption2, mac: .caption, weight: .semibold))
                        .rotationEffect(.degrees(showsDetails ? 90 : 0))
                }
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textSecondary)
                .padding(.vertical, 4)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(Text(showsDetails ? "Expanded" : "Collapsed"))
            .accessibilityIdentifier("\(identifierPrefix)Details")
            if showsDetails {
                Text(status.detailsText(appBuild: AppBuild.label))
                    .font(.ramp(iOS: .caption, mac: .subheadline, design: .monospaced))
                    .foregroundStyle(PalTokens.textSecondary)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(PalTokens.control, in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
                    .accessibilityIdentifier("\(identifierPrefix)DetailsText")
                SetupButton(
                    title: String(localized: "Copy details"), symbol: "doc.on.doc", identifier: "\(identifierPrefix)CopyDetails"
                ) {
                    Pasteboard.string = status.detailsText(appBuild: AppBuild.label)
                }
            }
        }
    }
}
