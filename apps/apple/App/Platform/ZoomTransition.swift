import SwiftUI

enum ZoomSource: Hashable {
    case chat(botName: String)
    case room(id: String)
    case botProfile(botName: String)
    case roomDetails(id: String)
    case thread(id: String, exchangeID: String?)
    case image(attachmentID: String)
    case video(attachmentID: String)
    case document(attachmentID: String)
    case connectApp(id: String)

    init?(route: AppRoute) {
        switch route {
        case .chat(let name): self = .chat(botName: name)
        case .room(let id): self = .room(id: id)
        case .botProfile(let name): self = .botProfile(botName: name)
        case .botThread(let thread): self = .thread(id: thread.threadID, exchangeID: thread.focusExchangeID)
        case .library, .routines, .computer, .slack, .discord, .telegram, .messagingSettings, .channels,
             .botModel, .botKeys, .botVault, .kanban:
            return nil
        }
    }
}

private struct ZoomNamespaceKey: EnvironmentKey {
    static let defaultValue: Namespace.ID? = nil
}

extension EnvironmentValues {
    var zoomNamespace: Namespace.ID? {
        get { self[ZoomNamespaceKey.self] }
        set { self[ZoomNamespaceKey.self] = newValue }
    }
}

extension View {
    func zoomScope() -> some View {
        #if os(iOS)
        modifier(ZoomScope())
        #else
        self
        #endif
    }

    func zoomSource(_ source: ZoomSource) -> some View {
        #if os(iOS)
        modifier(ZoomSourceAnchor(source: source))
        #else
        self
        #endif
    }

    func zoomDestination(_ source: ZoomSource?) -> some View {
        #if os(iOS)
        modifier(ZoomDestinationTransition(source: source))
        #else
        self
        #endif
    }
}

#if os(iOS)
private struct ZoomScope: ViewModifier {
    @Namespace private var namespace
    @Environment(\.horizontalSizeClass) private var sizeClass

    func body(content: Content) -> some View {
        content.environment(\.zoomNamespace, ShellLayout.usesSplit(sizeClass) ? nil : namespace)
    }
}

private struct ZoomSourceAnchor: ViewModifier {
    let source: ZoomSource

    @Environment(\.zoomNamespace) private var namespace

    func body(content: Content) -> some View {
        if let namespace {
            content.matchedTransitionSource(id: source, in: namespace)
        } else {
            content
        }
    }
}

private struct ZoomDestinationTransition: ViewModifier {
    let source: ZoomSource?

    @Environment(\.zoomNamespace) private var namespace

    func body(content: Content) -> some View {
        if let namespace, let source {
            content.navigationTransition(.zoom(sourceID: source, in: namespace))
        } else {
            content
        }
    }
}
#endif
