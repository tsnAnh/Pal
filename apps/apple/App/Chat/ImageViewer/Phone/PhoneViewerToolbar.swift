#if os(iOS)
import PalChat
import PalDesign
import SwiftUI

struct PhoneViewerToolbar: ViewModifier {
    let title: String
    let actions: [ViewerAction]
    let disabled: Set<ViewerAction>
    let identifierPrefix: String
    let saveSymbol: String
    let perform: (ViewerAction) -> Void

    func body(content: Content) -> some View {
        content
            .navigationTitle(title)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    PalCloseButton { perform(.close) }
                        .accessibilityIdentifier(identifier(.close))
                }
                ToolbarItemGroup(placement: .primaryAction) {
                    ForEach(actions.filter { $0 != .close }, id: \.self) { action in
                        Button { perform(action) } label: { Label(action.label, palIcon: symbol(action)) }
                            .disabled(disabled.contains(action))
                            .accessibilityIdentifier(identifier(action))
                    }
                }
            }
            .toolbarTitleDisplayMode(.inline)
    }

    private func symbol(_ action: ViewerAction) -> String {
        switch action {
        case .edit: "pencil"
        case .share: "square.and.arrow.up"
        case .copy: "doc.on.doc"
        case .download: saveSymbol
        case .openInBrowser: "arrow.up.right.square"
        case .close: "xmark"
        }
    }

    private func identifier(_ action: ViewerAction) -> String {
        switch action {
        case .edit: "\(identifierPrefix)Edit"
        case .share: "\(identifierPrefix)Share"
        case .copy: "\(identifierPrefix)Copy"
        case .download: "\(identifierPrefix)Save"
        case .openInBrowser: "\(identifierPrefix)OpenInBrowser"
        case .close: "\(identifierPrefix)Close"
        }
    }
}

extension View {
    func phoneViewerToolbar(
        title: String,
        actions: [ViewerAction],
        disabled: Set<ViewerAction> = [],
        identifierPrefix: String,
        saveSymbol: String = "square.and.arrow.up",
        perform: @escaping (ViewerAction) -> Void
    ) -> some View {
        modifier(
            PhoneViewerToolbar(
                title: title, actions: actions, disabled: disabled, identifierPrefix: identifierPrefix,
                saveSymbol: saveSymbol, perform: perform
            )
        )
    }
}
#endif
