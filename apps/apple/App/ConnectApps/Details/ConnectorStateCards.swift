import PalAuth
import PalConnect
import PalDesign
import SwiftUI

struct ConnectorPanel<Content: View>: View {
    var radius = ConnectMetrics.statusRadius
    @ViewBuilder let content: Content

    @Environment(\.detailsMargin) private var margin

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        VStack(alignment: .leading, spacing: 12) { content }
            .padding(ConnectMetrics.statusInset)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(PalTokens.elevated, in: shape)
            .overlay(shape.strokeBorder(PalTokens.panelBorder, lineWidth: 1))
            .padding(.horizontal, margin)
            .padding(.top, ConnectMetrics.statusTop)
    }
}

struct ConnectorStatusBlock: View {
    let model: ConnectorDetailsModel

    var body: some View {
        switch model.status {
        case .note: ConnectorNote()
        case .signingIn(let controller): ConnectorSignInCard(model: model, controller: controller)
        case .failed(let failure): ConnectorIssueCard(failure: failure) { model.fix(failure) }
        case .none: EmptyView()
        }
    }
}

struct ConnectorNote: View {
    @Environment(\.detailsMargin) private var margin

    private var text: some View {
        Text("Accounts, tools and skills appear after you connect.")
            .font(.subheadline)
            .foregroundStyle(PalTokens.textSecondary)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("connectorDetailsNotConnectedNote")
    }

    var body: some View {
        #if os(macOS)
        ConnectorPanel { text }
        #else
        text
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, margin + 4)
            .padding(.top, 12)
        #endif
    }
}

struct ConnectorIssueCard: View {
    let failure: ConnectorIssue
    let fix: () -> Void

    @Environment(\.detailsMargin) private var margin

    var body: some View {
        ConnectorPanel(radius: ConnectMetrics.failureRadius) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                PalIcon(failure.symbol, ink: .destructive)
                    .font(.headline)
                    .accessibilityHidden(true)
                Text(failure.title)
                    .font(.headline)
                    .foregroundStyle(PalTokens.textPrimary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("connectorFailureTitle")
            }
            Text(failure.cause)
                .font(.subheadline)
                .foregroundStyle(PalTokens.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("connectorFailureCause")
            ConnectorInkButton(title: failure.actionTitle, identifier: "connectorFailureAction", action: fix)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectorFailure")
    }
}

struct ConnectorInkButton: View {
    let title: String
    let identifier: String
    var isBusy = false
    var fills = false
    var keepsInkWhileBusy = false
    let action: () -> Void

    @Environment(\.colorScheme) private var colorScheme

    private var spinnerScheme: ColorScheme {
        guard keepsInkWhileBusy else { return colorScheme }
        return colorScheme == .dark ? .light : .dark
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                if isBusy { ProgressView().controlSize(.small).environment(\.colorScheme, spinnerScheme) }
                Text(title)
            }
            .frame(maxWidth: fills ? .infinity : ConnectMetrics.inkButtonWidth, minHeight: ConnectMetrics.inkButtonHeight)
        }
        .glassButtonStyle(prominent: true)
        .disabled(isBusy && !keepsInkWhileBusy)
        .allowsHitTesting(!isBusy)
        .accessibilityIdentifier(identifier)
    }
}

struct ConnectorWaitingCapsule: View {
    var body: some View {
        HStack(spacing: 8) {
            ProgressView().controlSize(.small)
            Text("Connecting")
        }
        .font(.body)
        .foregroundStyle(PalTokens.textSecondary)
        .frame(maxWidth: .infinity, minHeight: ConnectMetrics.inkButtonHeight)
        .background(PalTokens.control, in: Capsule())
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("connectorDetailsWaiting")
    }
}

struct ConnectorSignInCard: View {
    let model: ConnectorDetailsModel
    let controller: McpSignInController

    @State private var address = ""
    @State private var clipboardMark: Int?
    @Environment(\.detailsMargin) private var margin

    var body: some View {
        Group {
            switch controller.phase {
            case .pasteAddress: ConnectorPanel { paste }
            case .waitingForAdmin: ConnectorPanel { admin }
            default: waiting
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectorSignIn")
        .onDisappear(perform: scrub)
    }

    private var waitingCopy: (title: String, body: String) { McpSignInSteps.waiting(vendor: controller.vendor) }

    @ViewBuilder
    private var waiting: some View {
        #if os(macOS)
        ConnectorPanel {
            HStack(spacing: 10) {
                ProgressView().controlSize(.small)
                title(waitingCopy.title, id: "connectorSignInTitle")
            }
            bodyText(waitingCopy.body, id: "connectorSignInBody")
            actions
        }
        #else
        VStack(spacing: 4) {
            bodyText(waitingCopy.body, id: "connectorSignInBody")
                .multilineTextAlignment(.center)
            actions
        }
        .padding(.horizontal, margin + 4)
        .padding(.top, 12)
        #endif
    }

    @ViewBuilder
    private var paste: some View {
        title(String(localized: "Paste the address"), id: "mcpSignInPasteTitle")
        bodyText(
            String(localized: "After you approve, the page will fail to load. Copy its address and paste it here."),
            id: "mcpSignInPasteInstructions"
        )
        if !controller.platform.returnsAutomatically {
            bodyText(String(localized: "Automatic return isn't available on this device, so this one step is manual."), id: "mcpSignInPasteManualNote")
        }
        McpPasteField(controller: controller, address: $address, clipboardMark: $clipboardMark, submit: submit)
        ConnectorInkButton(
            title: String(localized: "Finish sign-in"), identifier: "connectorSignInFinish", isBusy: controller.isSubmitting, action: submit
        )
        .disabled(McpPasteShape.of(address) != .valid)
        actions
    }

    @ViewBuilder
    private var admin: some View {
        let copy = McpSignInSteps.admin(vendor: controller.vendor)
        title(copy.title, id: "connectorSignInTitle")
        bodyText(copy.body, id: "connectorSignInBody")
        Button(String(localized: "Done")) { Task { await model.endSignIn() } }
            .glassButtonStyle()
            .accessibilityIdentifier("connectorSignInClose")
    }

    @ViewBuilder
    private var actions: some View {
        HStack(spacing: 12) {
            if controller.canReopen {
                Button(String(localized: "Open the sign-in page again")) { controller.reopen() }
                    .glassButtonStyle()
                    .disabled(controller.isSubmitting)
                    .accessibilityIdentifier("connectorSignInReopen")
            }
            Button(String(localized: "Cancel")) {
                address = ""
                scrub()
                Task { await model.endSignIn() }
            }
            .buttonStyle(.plain)
            .font(.subheadline)
            .foregroundStyle(PalTokens.textSecondary)
            .accessibilityIdentifier("connectorSignInCancel")
        }
    }

    private func title(_ text: String, id: String) -> some View {
        Text(text)
            .font(.headline)
            .foregroundStyle(PalTokens.textPrimary)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier(id)
    }

    private func bodyText(_ text: String, id: String) -> some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(PalTokens.textSecondary)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(id)
    }

    private func submit() {
        let value = address
        guard McpPasteShape.of(value) == .valid else { return }
        address = ""
        scrub()
        Task { await controller.submit(value) }
    }

    private func scrub() {
        guard let mark = clipboardMark else { return }
        PasteboardScrub(SystemPasteboard()).clear(ifUnchangedSince: mark)
        clipboardMark = nil
    }
}
