#if os(iOS)
import PalConnect
import PalDesign
import SwiftUI
import UIKit

struct AppsPhoneRoot<Header: View>: View {
    @Bindable var model: ConnectAppsModel
    let close: (() -> Void)?
    let header: (CGFloat) -> Header

    @Environment(\.hermesTheme) private var theme
    @State private var shownConnector: CustomConnectorModel?

    private var showsInstalled: Binding<Bool> {
        Binding(
            get: { model.navigation.screen == .installed },
            set: { if !$0 { model.leaveInstalled() } }
        )
    }

    private var showsCustomConnector: Binding<Bool> {
        Binding(
            get: { model.customConnector != nil },
            set: { if !$0, model.customConnector != nil { Task { await model.leaveCustomConnector() } } }
        )
    }

    var body: some View {
        Group {
            if close != nil {
                NavigationStack { page }
                    .tint(.primary)
            } else {
                page
            }
        }
        .onChange(of: model.customConnector?.id, initial: true) {
            if let connector = model.customConnector { shownConnector = connector }
        }
        .onChange(of: model.navigation.screen) { dismissKeyboard() }
        .onChange(of: model.customConnector?.id) { dismissKeyboard() }
    }

    private var page: some View {
        SheetChrome(
            title: String(localized: "Apps"),
            leading: close == nil ? .back : .close,
            accessibilityIdentifier: "connectApps",
            leadingAccessibilityIdentifier: close == nil ? "connectApps-back" : "connectApps-close",
            onLeading: { close?() },
            content: { AppsWorkbench(model: model, reservesCloseButton: false, header: header) }
        )
        .environment(\.sheetChromeHostedInNavigation, true)
        .connectorDetailsDestination(model)
        .navigationDestination(isPresented: showsInstalled) {
            SheetChrome(
                title: String(localized: "Connected apps"),
                leading: .back,
                accessibilityIdentifier: "connectAppsInstalled",
                leadingAccessibilityIdentifier: "connectAppsInstalledBack",
                onLeading: { model.leaveInstalled() },
                content: { AppsInstalledList(model: model) }
            )
            .environment(\.sheetChromeHostedInNavigation, true)
        }
        .navigationDestination(isPresented: showsCustomConnector) {
            if let connector = model.customConnector ?? shownConnector {
                SheetChrome(
                    leading: .back,
                    accessibilityIdentifier: "customConnectorScreen",
                    onLeading: { Task { await model.leaveCustomConnector() } },
                    content: {
                        CustomConnectorForm(model: connector, style: .phone(theme)) { Task { await model.leaveCustomConnector() } }
                    }
                )
                .environment(\.sheetChromeHostedInNavigation, true)
            }
        }
    }

    private func dismissKeyboard() {
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }
}
#endif
