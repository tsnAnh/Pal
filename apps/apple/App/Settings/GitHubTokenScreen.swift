import PalBotProfile
import PalDesign
import SwiftUI

enum GitHubTokenCopy {
    static let title = "GitHub for this machine"
    static let rowSubtitle = "Used by gh and the faker-kit tools on this host"
    static let setup = "One sign-in serves every bot on this host. Pal never sees the token."
    static let registration = "Register once: GitHub Settings, Developer settings, OAuth Apps, New. Name: Pal. Homepage and callback: any URL. Tick Enable Device Flow. Copy the client ID and paste it here. If your organization restricts third-party apps, an owner must approve Pal."
    static let developersURL = URL(string: "https://github.com/settings/developers")!
}

struct GitHubTokenScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: GitHubTokenModel
    @State private var showingSignIn = false
    @State private var clientID = ""

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        let connection = hub.connection
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        _model = LazyState { GitHubTokenModel(client: GitHubTokenClient(gateway: gateway), surfaces: connection.surfaces) }
    }

    var body: some View {
        SettingsPage(title: GitHubTokenCopy.title, identifier: "githubTokenScreen", back: back) {
            hero
            if model.needsClientID {
                SettingsCard(identifier: "githubTokenCard") {
                    clientIDRows
                    SettingsTileRow(
                        title: String(localized: "Open GitHub developer settings"), symbol: "arrow.up.right.square",
                        accessory: .external, identifier: "githubTokenRegister",
                        action: { ExternalLink.open(GitHubTokenCopy.developersURL) }
                    )
                }
            }
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                if let footnote = model.footnote {
                    SettingsFootnote(footnote, identifier: "githubTokenFootnote")
                }
                SettingsFootnote(
                    model.needsClientID ? GitHubTokenCopy.registration : GitHubTokenCopy.setup,
                    identifier: "githubTokenSetup")
                SettingsFootnote(GitHubTokenCopy.rowSubtitle, identifier: "githubTokenUsedBy")
            }
        }
        .task { await model.refresh() }
        .refreshable { await model.refresh() }
        .macSheet(isPresented: $showingSignIn, onDismiss: { Task { await model.closeSignIn() } }, size: .compact, content: {
            GitHubSignInCodeSheet(model: model) { showingSignIn = false }
        })
    }

    private var hero: some View {
        SettingsHeroLayout {
            BrandLogoTile(asset: ConnectorLogo.assetName("github"), monogram: "GH", size: .hero)
                .padding(.bottom, 10)
            SettingsHeroHeadline(text: model.headline, identifier: "githubTokenState")
            if let detail = model.status?.detail { SettingsHeroDetail(text: detail, identifier: "githubTokenScopes") }
            SettingsHeroButtons {
                if model.canSignIn, !model.needsClientID {
                    Button(model.status?.isSignedIn == true ? "Sign in again" : "Sign in", action: signIn)
                        .glassButtonStyle(prominent: model.status?.isSignedIn != true)
                        .accessibilityIdentifier("githubTokenSignIn")
                }
                Button("Refresh") { Task { await model.refresh() } }
                    .glassButtonStyle()
                    .accessibilityIdentifier("githubTokenRefresh")
            }
        }
    }

    @ViewBuilder
    private var clientIDRows: some View {
        PalTextField("Client ID", text: $clientID, prompt: Text("OAuth app client ID"))
            .autocorrectionDisabled()
            .submitLabel(.done)
            .onSubmit { Task { await model.saveClientID(clientID) } }
            .padding(.horizontal, SettingsSurface.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .accessibilityLabel(Text("Client ID"))
            .accessibilityIdentifier("githubTokenClientID")
        SettingsTileRow(
            title: clientIDTitle, symbol: "key", value: clientIDValue,
            identifier: "githubTokenClientIDSave", action: { Task { await model.saveClientID(clientID) } }
        )
    }

    private var clientIDTitle: String {
        model.clientIDState == .saving ? String(localized: "Saving…") : String(localized: "Save client ID")
    }

    private var clientIDValue: String? {
        switch model.clientIDState {
        case .saved: String(localized: "Saved")
        case .failed: String(localized: "Couldn't save")
        case .idle, .saving: nil
        }
    }

    private func signIn() {
        showingSignIn = true
        Task { await model.beginSignIn() }
    }
}

private struct GitHubSignInCodeSheet: View {
    let model: GitHubTokenModel
    let close: () -> Void

    var body: some View {
        #if os(macOS)
        SheetChrome(title: "Sign in to GitHub", accessibilityIdentifier: "githubSignInSheet", onLeading: close) {
            VStack(spacing: 16) { content }
                .frame(maxWidth: .infinity)
                .padding(.horizontal, 24)
        }
        #else
        VStack(spacing: 16) {
            Text("Sign in to GitHub")
                .hermesText(.sheetTitle)
                .foregroundStyle(PalTokens.textPrimary)
            content
        }
        .frame(maxWidth: .infinity)
        .padding(24)
        .background(PalTokens.elevated)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("githubSignInSheet")
        .presentationDetents([.medium, .large])
        #endif
    }

    @ViewBuilder
    private var content: some View {
        switch model.signIn {
        case .starting, nil:
            ProgressView().accessibilityIdentifier("githubSignInStarting")
        case .code(let code):
            VStack(spacing: 16) {
                message("Open GitHub and enter this code to approve Pal.")
                ServiceSignInCodeCard(code: code.userCode).id(code.sessionID)
                Button("Open GitHub") {
                    ExternalLink.open(code.verificationURL)
                }
                .glassButtonStyle(prominent: true)
                .accessibilityIdentifier("githubSignInOpen")
                message("Waiting for approval…")
                closeButton("Cancel")
            }
        case .signedIn(let login):
            message(login.map { "Signed in as \($0)." } ?? "Signed in.")
            closeButton("Done", prominent: true)
        case .denied:
            message("Sign-in was denied.")
            retryButtons
        case .expired:
            message("That code expired.")
            retryButtons
        case .organizationApproval:
            message("An organization owner must approve Pal in the organization's settings, then sign in again.")
            retryButtons
        case .failed(let text):
            message(text)
            retryButtons
        }
    }

    private var retryButtons: some View {
        VStack(spacing: 8) {
            Button("Try again") {
                Task { await model.beginSignIn() }
            }
            .glassButtonStyle(prominent: true)
            .accessibilityIdentifier("githubSignInRetry")
            closeButton("Close")
        }
    }

    private func closeButton(_ title: String, prominent: Bool = false) -> some View {
        Button(title, action: close)
            .glassButtonStyle(prominent: prominent)
            .accessibilityIdentifier("githubSignInClose")
    }

    private func message(_ text: String) -> some View {
        Text(text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(PalTokens.textSecondary)
            .multilineTextAlignment(.center)
    }
}
