import PalConnect
import PalDesign
import PalProtocol
import SwiftUI

struct ConnectorDetailsScreen: View {
    @State var model: ConnectorDetailsModel
    let back: () -> Void

    @Environment(\.hermesTheme) private var theme
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var sizeClass
    #endif

    init(model: ConnectorDetailsModel, back: @escaping () -> Void) {
        _model = State(initialValue: model)
        self.back = back
    }

    private var margin: CGFloat {
        #if os(macOS)
        ConnectMetrics.paneMargin
        #else
        sizeClass == .regular ? 40 : ConnectMetrics.groupMargin
        #endif
    }

    var body: some View {
        let surface = Color(theme.palette.sheetBackground)
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .background(surface.ignoresSafeArea())
            .environment(\.detailsMargin, margin)
            .task { await model.refresh() }
            .task(id: model.signIn?.id) { await model.signIn?.start() }
            .onChange(of: model.current.state) { _, _ in Task { await model.refresh() } }
            .onChange(of: model.signIn?.phase) { _, phase in model.signInPhaseChanged(phase) }
            .onDisappear { Task { await model.endSignIn() } }
            .modifier(ConnectorDetailsChrome(title: setupTitle, back: back))
            .disconnectConfirmation(model.parent)
    }

    private var setupTitle: String? {
        guard case .setup? = model.onePassword?.phase else { return nil }
        return String(localized: "Connect 1Password", table: "OnePassword")
    }

    @ViewBuilder
    private var content: some View {
        if let onePassword = model.onePassword {
            OnePasswordScreen(details: model, model: onePassword)
        } else {
            catalogContent
        }
    }

    private var catalogContent: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                header
                if model.app == nil {
                    unavailable
                } else {
                    ConnectorStatusBlock(model: model)
                    sections
                }
            }
            .padding(.bottom, PalMetrics.cardGap)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private var tile: some View {
        ConnectorLogoTile(app: model.current, size: ConnectMetrics.heroTileSize, radius: ConnectMetrics.heroTileRadius)
    }

    private var nameText: some View {
        Text(model.current.name)
            .font(.ramp(iOS: .title2, mac: .title2, weight: .semibold))
            .foregroundStyle(PalTokens.textPrimary)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("connectorDetailsName")
    }

    @ViewBuilder
    private var sublineText: some View {
        if !model.subline.isEmpty {
            Text(model.subline)
                .font(.subheadline)
                .foregroundStyle(PalTokens.textSecondary)
                .accessibilityIdentifier("connectorDetailsSubline")
        }
    }

    @ViewBuilder
    private var header: some View {
        VStack(alignment: .leading, spacing: 0) {
            #if os(macOS)
            HStack(spacing: 14) {
                tile
                VStack(alignment: .leading, spacing: 2) {
                    nameText.lineLimit(1).truncationMode(.tail)
                    sublineText.lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if model.app != nil { primaryAction }
            }
            .padding(.horizontal, margin)
            .padding(.top, 8)
            #else
            VStack(spacing: 6) {
                tile
                    .padding(.bottom, 6)
                nameText.multilineTextAlignment(.center)
                sublineText.multilineTextAlignment(.center)
                if model.app != nil { primaryAction.padding(.top, 14) }
            }
            .frame(maxWidth: .infinity)
            .padding(.horizontal, margin)
            .padding(.top, 8)
            #endif
            if case .catalog(let entry) = model.current.source, !entry.description.isEmpty {
                Text(entry.description)
                    .font(.ramp(iOS: .subheadline, mac: .body))
                    .foregroundStyle(PalTokens.textSecondary)
                    .lineSpacing(2)
                    .multilineTextAlignment(ConnectMetrics.detailTextAlignment)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: ConnectMetrics.detailFrameAlignment)
                    .padding(.horizontal, margin)
                    .padding(.top, 14)
                    .accessibilityIdentifier("connectorDetailsDescription")
            }
        }
    }

    @ViewBuilder
    private var primaryAction: some View {
        if model.isConnected, let expired = model.accountNeedingSignIn {
            VStack(spacing: 10) {
                ConnectorInkButton(
                    title: String(localized: "Sign in again"),
                    identifier: "connectorDetailsSignInAgain",
                    isBusy: model.accountBusy.contains(expired.name)
                ) { model.signInAgain(expired.name) }
                    .disabled(model.isWorking)
                Button("Disconnect", role: .destructive) { model.disconnect() }
                    .buttonStyle(.borderless)
                    .disabled(model.isWorking)
                    .accessibilityIdentifier("connectorDetailsDisconnect")
            }
        } else if model.isConnected {
            Button { model.disconnect() } label: {
                Text("Disconnect").frame(maxWidth: ConnectMetrics.inkButtonWidth, minHeight: ConnectMetrics.inkButtonHeight)
            }
            .glassButtonStyle()
            .disabled(model.isWorking)
            .accessibilityIdentifier("connectorDetailsDisconnect")
        } else if model.signInInProgress, ConnectMetrics.waitsInHeader {
            ConnectorWaitingCapsule()
        } else if let title = model.rowState.actionTitle {
            ConnectorInkButton(title: title, identifier: "connectorDetailsConnect", isBusy: false) { model.connect() }
                .disabled(model.isWorking)
        }
    }

    @ViewBuilder
    private var sections: some View {
        if model.isConnected {
            ConnectorAccountsCard(model: model)
            ConnectorToolsCard(model: model)
            if model.parent.supportsAccess, let slug = model.slug { ConnectorAccessCard(parent: model.parent, connector: slug) }
            if !model.skills.isEmpty { ConnectorSkillsCard(skills: model.skills) }
        }
        let information = ConnectorInformation.rows(for: model.current)
        if !information.isEmpty { ConnectorInformationCard(rows: information) }
    }

    private var unavailable: some View {
        VStack(spacing: 14) {
            PalIcon("exclamationmark.triangle", ink: .secondary)
                .font(.ramp(iOS: .title2, mac: .largeTitle))
                .frame(width: 54, height: 54)
                .background(PalTokens.control, in: Circle())
            Text("Couldn't load this app")
                .font(.ramp(iOS: .headline, mac: .title3, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
            Text("Check your connection to Pal and try again.")
                .font(.ramp(iOS: .subheadline, mac: .body))
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
            Button("Try again") { Task { await model.retryApp() } }
                .glassButtonStyle(prominent: true)
                .accessibilityIdentifier("connectorDetailsRetry")
        }
        .frame(maxWidth: 420)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 28)
        .padding(.top, 36)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectorDetailsUnavailable")
    }
}

private struct ConnectorDetailsChrome: ViewModifier {
    let title: String?
    let back: () -> Void

    func body(content: Content) -> some View {
        #if os(macOS)
        content
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("connectorDetails")
            .padding(.top, MacMetrics.topBarHeight)
            .overlay(alignment: .top) {
                ConnectMacTitleBar(title: title ?? String(localized: "Apps"), trailing: { EmptyView() })
            }
            .overlay(alignment: .topLeading) {
                SheetGlassButton(leading: .back, clear: true, accessibilityIdentifier: "connectorDetailsBack", action: back)
                    .padding(.top, PalMetrics.macPanelCloseTopInset)
                    .padding(.leading, PalMetrics.macPanelCloseLeadingInset)
            }
            .preference(key: MacPanelCloseKey.self, value: MacPanelCloseOverride(hidden: true))
        #else
        SheetChrome(title: title, leading: .back, accessibilityIdentifier: "connectorDetails", onLeading: back) { content }
        #endif
    }
}
