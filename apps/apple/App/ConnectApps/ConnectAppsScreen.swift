import PalBotProfile
import PalConnect
import PalDesign
import PalProtocol
import SwiftUI

struct ConnectAppsScreen<Header: View>: View {
    @State var model: ConnectAppsModel
    let focus: String?
    let setup: AppsSetupRequest?
    let close: (() -> Void)?
    let header: (CGFloat) -> Header

    @Environment(\.scenePhase) private var scenePhase

    init(
        model: ConnectAppsModel, focus: String? = nil, setup: AppsSetupRequest? = nil, close: (() -> Void)?,
        @ViewBuilder header: @escaping (CGFloat) -> Header
    ) {
        _model = State(initialValue: model)
        self.focus = focus
        self.setup = setup
        self.close = close
        self.header = header
    }

    var body: some View {
        chrome
            .task {
                await model.start()
                model.land(on: focus, setup: setup)
            }
            .googleSignInReload(model)
            .onDisappear { Task { await model.stop() } }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { Task { await model.devices.refresh() } }
            }
            .modifier(ConnectAppsPresentations(model: model))
            .modifier(T3CodeSheet(model: model))
            .modifier(ShopifySheet(model: model))
            .modifier(DiscordFlowSheet(model: model))
            .modifier(GoogleAdsFlowSheet(model: model))
    }

    @ViewBuilder
    private var chrome: some View {
        #if os(macOS)
        AppsMacRoot(model: model, reservesCloseButton: close != nil, header: header)
        #else
        AppsPhoneRoot(model: model, close: close, header: header)
        #endif
    }
}

private struct ConnectAppsPresentations: ViewModifier {
    @Bindable var model: ConnectAppsModel

    private func mcpSignInSheet(_ controller: McpSignInController) -> some View {
        McpSignInSheet(controller: controller) { model.mcpSignIn = nil }
    }

    @ViewBuilder
    private var slackSheet: some View {
        if let target = model.slackTarget {
            SlackEntryView(
                botName: target.botName, displayName: target.displayName, spec: target.spec, services: target.services,
                source: target.source, closeSheet: { model.closeSlack() }
            )
        }
    }

    func body(content: Content) -> some View {
        content
            .macAlert(item: $model.notice) { notice in
                MacDialogContent(
                    notice.title,
                    message: notice.message,
                    actions: [MacDialogAction(String(localized: "OK"), role: .cancel)]
                )
            }
            .disconnectConfirmation(model, presents: model.openDetailsRoute == nil)
            .macSheet(isPresented: $model.showsSkills, size: .wide) {
                SkillsCatalogSheet(model: model.makeSkillsModel(), botName: model.botName) { model.showsSkills = false }
            }
            .macSheet(item: $model.sheetSignIn, onDismiss: { Task { await model.reload() } }, size: .stepper, content: mcpSignInSheet)
            .macSheet(
                isPresented: $model.showsSlack,
                onDismiss: { Task { await model.loadSlack() } },
                size: .stepper,
                content: { slackSheet }
            )
            .modifier(OwnerSetupSheet(model: model))
            .macSheet(item: $model.keyRequest, size: .compact) { request in
                CapabilityKeyEntrySheet(model: model, request: request)
                    .secretEntrySheet()
            }
            .macSheet(item: $model.credentialPrompt, size: .compact) { prompt in
                CredentialSheet(prompt: prompt, botName: model.botName) { values in
                    Task { await model.connect(prompt.app, credentials: values, account: prompt.account) }
                }
            }
    }
}

private struct DisconnectConfirmation: ViewModifier {
    let model: ConnectAppsModel
    let presents: Bool

    private var target: Binding<ConnectDisconnectTarget?> {
        Binding(get: { presents ? model.disconnectTarget : nil }, set: { if presents { model.disconnectTarget = $0 } })
    }

    private func dialog(_ target: ConnectDisconnectTarget) -> MacDialogContent {
        let copy = DisconnectCopy(target, botName: model.botName)
        return MacDialogContent(
            copy.title,
            message: copy.message,
            actions: [
                MacDialogAction(copy.confirm, role: .destructive) { Task { await model.disconnect(target) } },
                MacDialogAction(copy.cancel, role: .cancel),
            ]
        )
    }

    func body(content: Content) -> some View {
        content.macAlert(item: target) { dialog($0) }
    }
}

extension View {
    func disconnectConfirmation(_ model: ConnectAppsModel, presents: Bool = true) -> some View {
        modifier(DisconnectConfirmation(model: model, presents: presents))
    }
}

struct DisconnectCopy {
    let title: String
    let message: String
    let confirm: String
    let cancel: String

    init(_ target: ConnectDisconnectTarget, botName: String) {
        switch target {
        case .app(let app) where app.isOnePassword:
            title = String(localized: "Disconnect 1Password?", table: "OnePassword")
            message = String(localized: """
                Pal deletes the token and every bot loses access. Delete the service account in 1Password too, so \
                the token stops working everywhere.
                """, table: "OnePassword")
            confirm = String(localized: "Disconnect", table: "OnePassword")
            cancel = String(localized: "Cancel", table: "OnePassword")
        case .app(let app):
            title = String(localized: "Disconnect \(app.name)?")
            message = String(localized: "\(botName) loses access to this app until you connect it again.")
            confirm = String(localized: "Disconnect")
            cancel = String(localized: "Cancel")
        }
    }
}

private struct OwnerSetupSheet: ViewModifier {
    @Bindable var model: ConnectAppsModel

    func body(content: Content) -> some View {
        content.macSheet(
            item: $model.ownerSetup,
            onDismiss: { Task { await model.reload() } },
            size: .stepper,
            content: { setup in OwnerSetupView(model: setup) }
        )
    }
}

struct CredentialSheet: View {
    let prompt: CredentialPrompt
    let botName: String
    let submit: ([String: String]) -> Void

    private var dismiss = SheetDismiss()
    @State private var values: [String: String] = [:]

    private var pending: String? { prompt.keys.first { values[$0] == nil } }

    private func purpose(for key: String) -> String {
        if !prompt.app.setup.isEmpty { return prompt.app.setup }
        return String(localized: "Paste the key for \(key). It is saved for \(botName) only and can't be read back.")
    }

    var body: some View {
        SheetChrome(
            title: "Connect \(prompt.app.name)",
            accessibilityIdentifier: "connectCredentials",
            onLeading: { dismiss() },
            content: {
                if let key = pending {
                    SecretEntryView(
                        connectorName: prompt.app.name,
                        accountLabel: botName,
                        purpose: purpose(for: key),
                        fieldLabel: key,
                        submitTitle: String(localized: "Connect"),
                        state: .idle,
                        identifiers: SecretEntryIdentifiers(
                            field: "connectCredential-\(key)", submit: "connectCredentialsSubmit",
                            cancel: "connectCredentialsCancel", status: "connectCredentialsStatus"
                        ),
                        onSubmit: { value in
                            values[key] = value
                            if pending == nil {
                                submit(values)
                                dismiss()
                            }
                        },
                        onCancel: { dismiss() }
                    )
                    .id(key)
                    .padding(.horizontal, PalMetrics.screenMargin)
                    .macOnly { view in ScrollView { view }.scrollBounceBehavior(.basedOnSize) }
                }
            }
        )
        .presentationDetents([.medium, .large])
    }
}
