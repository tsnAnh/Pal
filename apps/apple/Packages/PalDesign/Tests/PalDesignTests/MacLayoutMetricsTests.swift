import CoreGraphics
@testable import PalDesign
import Testing

@Suite("Mac shell width allocation")
struct MacLayoutMetricsTests {
    private static let windows: [CGFloat] = [MacLayoutMetrics.windowMin, 780, 900, 1_000, 1_100, 1_280]
    private static let sidebars: [CGFloat] = [
        MacLayoutMetrics.sidebarWidthRange.lowerBound,
        MacLayoutMetrics.sidebarWidth,
        MacLayoutMetrics.sidebarWidthRange.upperBound,
    ]
    private static let defaultWindow = MacLayoutMetrics.defaultWindowWidth

    @Test func theDefaultWindowIsElevenHundredBySevenSixtyAndTheMinimumIsSixEightyWide() {
        #expect(MacLayoutMetrics.defaultWindowWidth == 1_100)
        #expect(MacLayoutMetrics.defaultWindowHeight == 760)
        #expect(MacLayoutMetrics.windowMin == 680)
        #expect(MacLayoutMetrics.windowMin >= MacLayoutMetrics.chatColumnMin)
        #expect(MacLayoutMetrics.chatColumnMin <= MacLayoutMetrics.chatColumnMax)
    }

    @Test func theDefaultWindowDocksTheSidebarBesideTheProfilePane() {
        let allocation = MacShellLayoutState(details: .profile).allocate(window: Self.defaultWindow, sidebarWidth: MacLayoutMetrics.sidebarWidth)
        #expect(allocation.sidebar == .docked)
        #expect(allocation.details == .profile)
        #expect(allocation.chat == CGFloat(520))
        #expect(allocation.detailsOriginX == CGFloat(780))
    }

    @Test func theInspectorIsNarrowerThanTheProfile() {
        #expect(MacDetailsPane.inspector.width == 280)
        #expect(MacDetailsPane.profile.width == 320)
        #expect(MacDetailsPane.hidden.width == 0)
    }

    @Test func theChatColumnNeverFallsBelowItsMinimumAndTheColumnsFillTheWindow() {
        for window in Self.windows {
            for sidebar in Self.sidebars {
                for details in MacDetailsPane.allCases {
                    for shown in [true, false] {
                        let allocation = MacShellLayoutState(sidebarShown: shown, details: details).allocate(window: window, sidebarWidth: sidebar)
                        #expect(allocation.chat >= MacLayoutMetrics.chatColumnMin)
                        #expect(allocation.dockedSidebar + allocation.chat + allocation.dockedDetails == window)
                    }
                }
            }
        }
    }

    @Test func narrowingTheWindowHidesTheDetailsPaneBeforeTheSidebar() {
        let state = MacShellLayoutState(details: .inspector)
        let sidebar = MacLayoutMetrics.sidebarWidth
        let threshold = sidebar + MacLayoutMetrics.inspectorWidth + MacLayoutMetrics.chatColumnMin
        #expect(state.allocate(window: threshold, sidebarWidth: sidebar).details == .inspector)
        let narrower = state.allocate(window: threshold - 1, sidebarWidth: sidebar)
        #expect(narrower.details == .hidden)
        #expect(narrower.sidebar == .docked)
    }

    @Test func theSidebarCollapsesWhenItWouldStarveTheChatColumn() {
        let sidebar = MacLayoutMetrics.sidebarWidth
        let threshold = sidebar + MacLayoutMetrics.chatColumnMin
        #expect(MacShellLayoutState().allocate(window: threshold, sidebarWidth: sidebar).sidebar == .docked)
        let collapsed = MacShellLayoutState().allocate(window: threshold - 1, sidebarWidth: sidebar)
        #expect(collapsed.sidebar == .hidden)
        #expect(collapsed.chatOriginX == 0)
        #expect(collapsed.chat == threshold - 1)
    }

    @Test func aCollapsedSidebarFloatsOverTheChatOnlyWhenAskedAndTakesNoWidth() {
        let window = MacLayoutMetrics.windowMin
        let floating = MacShellLayoutState(floating: .sidebar).allocate(window: window, sidebarWidth: MacLayoutMetrics.sidebarWidth)
        #expect(floating.sidebar == .overlay)
        #expect(floating.chat == window)
        #expect(floating.chatOriginX == 0)
        #expect(MacShellLayoutState().allocate(window: window, sidebarWidth: MacLayoutMetrics.sidebarWidth).sidebar == .hidden)
    }

    @Test func aDetailsPaneThatCannotDockFloatsOnlyWhenAskedAndTakesNoWidth() {
        let window = MacLayoutMetrics.windowMin
        let asked = MacShellLayoutState(details: .profile, floating: .details).allocate(window: window, sidebarWidth: MacLayoutMetrics.sidebarWidth)
        #expect(asked.detailsPlacement == .overlay)
        #expect(asked.details == .profile)
        #expect(asked.chat == window)
        let resized = MacShellLayoutState(details: .profile).allocate(window: window, sidebarWidth: MacLayoutMetrics.sidebarWidth)
        #expect(resized.detailsPlacement == .hidden)
        #expect(resized.details == .hidden)
    }

    @Test func oneFloatingPaneAtATime() {
        let state = MacShellLayoutState(details: .inspector, floating: .sidebar)
        let allocation = state.allocate(window: MacLayoutMetrics.windowMin, sidebarWidth: MacLayoutMetrics.sidebarWidth)
        #expect(allocation.sidebar == .overlay)
        #expect(allocation.detailsPlacement == .hidden)
    }

    @Test func aHiddenSidebarStaysHiddenInAWideWindow() {
        let allocation = MacShellLayoutState(sidebarShown: false).allocate(window: 1_280, sidebarWidth: MacLayoutMetrics.sidebarWidth)
        #expect(allocation.sidebar == .hidden)
        #expect(allocation.chat == 1_280)
    }

    @Test func aFullWindowRouteHidesTheSidebarAndTheDetailsPane() {
        let allocation = MacShellLayoutState(details: .profile, floating: .details)
            .allocate(window: 1_280, sidebarWidth: MacLayoutMetrics.sidebarWidth, fullWindow: true)
        #expect(allocation.sidebar == .hidden)
        #expect(allocation.details == .hidden)
        #expect(allocation.chat == 1_280)
    }
}

@Suite("Leading bounded layout")
struct LeadingBoundedLayoutTests {
    @Test func aChildWiderThanItsColumnIsReportedAtTheColumnWidth() {
        #expect(LeadingBoundedLayout.boundedWidth(content: 460, limit: 258) == 258)
    }

    @Test func aNarrowerChildKeepsItsOwnWidth() {
        #expect(LeadingBoundedLayout.boundedWidth(content: 120, limit: 258) == 120)
    }

    @Test func noProposedWidthLeavesTheChildAlone() {
        #expect(LeadingBoundedLayout.boundedWidth(content: 460, limit: nil) == 460)
    }
}
