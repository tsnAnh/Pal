import CoreGraphics

public enum MacDetailsPane: String, CaseIterable, Sendable {
    case hidden
    case inspector
    case profile

    public var width: CGFloat {
        switch self {
        case .hidden: 0
        case .inspector: MacLayoutMetrics.inspectorWidth
        case .profile: MacLayoutMetrics.profileWidth
        }
    }
}

public enum MacPanePlacement: Sendable, Equatable {
    case docked
    case overlay
    case hidden
}

public enum MacFloatingPane: Sendable, Equatable {
    case sidebar
    case details
}

public struct MacShellLayoutState: Equatable, Sendable {
    public var sidebarShown: Bool
    public var details: MacDetailsPane
    public var floating: MacFloatingPane?

    public init(sidebarShown: Bool = true, details: MacDetailsPane = .hidden, floating: MacFloatingPane? = nil) {
        self.sidebarShown = sidebarShown
        self.details = details
        self.floating = floating
    }

    public func allocate(window: CGFloat, sidebarWidth: CGFloat, fullWindow: Bool = false) -> MacShellAllocation {
        if fullWindow {
            return MacShellAllocation(sidebar: .hidden, sidebarWidth: sidebarWidth, chat: window, details: .hidden, detailsPlacement: .hidden)
        }
        let docks = sidebarShown && MacLayoutMetrics.sidebarDocks(window: window, sidebarWidth: sidebarWidth)
        let sidebar: MacPanePlacement = docks ? .docked : floating == .sidebar ? .overlay : .hidden
        let beside = docks ? window - sidebarWidth : window
        let placement: MacPanePlacement = switch details {
        case .hidden: .hidden
        case _ where beside - details.width >= MacLayoutMetrics.chatColumnMin: .docked
        case _ where floating == .details: .overlay
        default: .hidden
        }
        let pane = placement == .hidden ? MacDetailsPane.hidden : details
        let chat = max(0, beside - (placement == .docked ? pane.width : 0))
        return MacShellAllocation(sidebar: sidebar, sidebarWidth: sidebarWidth, chat: chat, details: pane, detailsPlacement: placement)
    }
}

public struct MacShellAllocation: Equatable, Sendable {
    public let sidebar: MacPanePlacement
    public let sidebarWidth: CGFloat
    public let chat: CGFloat
    public let details: MacDetailsPane
    public let detailsPlacement: MacPanePlacement

    public var dockedSidebar: CGFloat { sidebar == .docked ? sidebarWidth : 0 }
    public var dockedDetails: CGFloat { detailsPlacement == .docked ? details.width : 0 }
    public var chatOriginX: CGFloat { dockedSidebar }
    public var detailsOriginX: CGFloat { dockedSidebar + chat }
}

public enum MacLayoutMetrics {
    public static let sidebarWidth: CGFloat = 260
    public static let sidebarWidthRange: ClosedRange<CGFloat> = 240...360
    public static let overlayInset: CGFloat = 8
    public static let inspectorWidth: CGFloat = 280
    public static let profileWidth: CGFloat = 320
    public static let toolbarHeight: CGFloat = 52
    public static let chatColumnMin: CGFloat = 520
    public static let chatColumnMax: CGFloat = 960
    public static let settingsColumnWidth: CGFloat = 560
    public static let windowMin: CGFloat = 680
    public static let windowMinHeight: CGFloat = 560
    public static let defaultWindowWidth: CGFloat = 1100
    public static let defaultWindowHeight: CGFloat = 760

    public static func sidebarDocks(window: CGFloat, sidebarWidth: CGFloat) -> Bool {
        window - sidebarWidth >= chatColumnMin
    }
}
