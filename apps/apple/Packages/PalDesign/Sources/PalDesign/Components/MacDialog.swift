import Observation
import SwiftUI

public enum MacDialogRole: Equatable, Sendable {
    case plain
    case destructive
    case cancel

    var buttonRole: ButtonRole? {
        switch self {
        case .plain: nil
        case .destructive: .destructive
        case .cancel: .cancel
        }
    }
}

public struct MacDialogAction: Identifiable {
    public let id = UUID()
    public let title: String
    public let role: MacDialogRole
    public let identifier: String?
    public let perform: @MainActor () -> Void

    public init(_ title: String, role: MacDialogRole = .plain, identifier: String? = nil, perform: @escaping @MainActor () -> Void = {}) {
        self.title = title
        self.role = role
        self.identifier = identifier
        self.perform = perform
    }
}

@MainActor
@Observable
public final class MacDialogCheckbox {
    public let title: String
    public let identifier: String
    public var isOn: Bool

    public init(_ title: String, identifier: String, isOn: Bool = false) {
        self.title = title
        self.identifier = identifier
        self.isOn = isOn
    }
}

public struct MacDialogContent {
    public let title: String
    public let message: String?
    public let checkbox: MacDialogCheckbox?
    public let actions: [MacDialogAction]

    public init(_ title: String, message: String? = nil, checkbox: MacDialogCheckbox? = nil, actions: [MacDialogAction]) {
        self.title = title
        self.message = message
        self.checkbox = checkbox
        self.actions = actions
    }
}

private struct MacWindowSizeKey: EnvironmentKey {
    static let defaultValue: MacWindowSize? = nil
}

@MainActor
@Observable
public final class MacWindowSize {
    public private(set) var size = CGSize.zero

    public init() {}

    public func update(_ next: CGSize) {
        if next != size { size = next }
    }
}

public extension EnvironmentValues {
    var macWindowSize: MacWindowSize? {
        get { self[MacWindowSizeKey.self] }
        set { self[MacWindowSizeKey.self] = newValue }
    }
}

public extension View {
    func macAlert(isPresented: Binding<Bool>, _ content: @escaping () -> MacDialogContent) -> some View {
        modifier(MacDialogPresentation(isPresented: isPresented, content: { isPresented.wrappedValue ? content() : nil }))
    }

    func macAlert<Item>(item: Binding<Item?>, _ content: @escaping (Item) -> MacDialogContent) -> some View {
        modifier(MacDialogPresentation(isPresented: macPresence(of: item), content: { item.wrappedValue.map(content) }))
    }

    func macConfirm(isPresented: Binding<Bool>, _ content: @escaping () -> MacDialogContent) -> some View {
        modifier(MacDialogPresentation(isPresented: isPresented, content: { isPresented.wrappedValue ? content() : nil }))
    }

    func macConfirm<Item>(item: Binding<Item?>, _ content: @escaping (Item) -> MacDialogContent) -> some View {
        modifier(MacDialogPresentation(isPresented: macPresence(of: item), content: { item.wrappedValue.map(content) }))
    }
}

private func macPresence<Item>(of item: Binding<Item?>) -> Binding<Bool> {
    Binding(get: { item.wrappedValue != nil }, set: { if !$0 { item.wrappedValue = nil } })
}

private struct MacDialogPresentation: ViewModifier {
    let isPresented: Binding<Bool>
    let content: () -> MacDialogContent?

    func body(content view: Content) -> some View {
        let dialog = content()
        view.alert(dialog?.title ?? "", isPresented: isPresented) {
            ForEach(dialog?.actions ?? []) { action in
                Button(action.title, role: action.role.buttonRole) { action.perform() }
                    .accessibilityIdentifier(action.identifier ?? action.title)
            }
        } message: {
            if let message = dialog?.message { Text(message) }
        }
        .modifier(MacDialogSuppression(checkbox: dialog?.checkbox))
    }
}

private struct MacDialogSuppression: ViewModifier {
    let checkbox: MacDialogCheckbox?

    @ViewBuilder
    func body(content: Content) -> some View {
        #if os(macOS)
        if let checkbox {
            content.dialogSuppressionToggle(
                checkbox.title,
                isSuppressed: Binding(get: { checkbox.isOn }, set: { checkbox.isOn = $0 })
            )
        } else {
            content
        }
        #else
        content
        #endif
    }
}
