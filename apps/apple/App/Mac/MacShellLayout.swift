#if os(macOS)
import PalDesign
import PalDiagnostics
import SwiftUI

struct MacShellLayout: Layout {
    let allocation: MacShellAllocation

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        PalPerf.event("shell.layout.size")
        return CGSize(
            width: max(proposal.width ?? MacLayoutMetrics.windowMin, MacLayoutMetrics.windowMin),
            height: max(proposal.height ?? MacLayoutMetrics.windowMinHeight, MacLayoutMetrics.windowMinHeight)
        )
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard subviews.count >= 2 else { return }
        PalPerf.event("shell.layout.place")
        let chat = max(0, bounds.width - allocation.dockedSidebar - (subviews.count > 2 ? allocation.dockedDetails : 0))
        subviews[0].place(
            at: bounds.origin, anchor: .topLeading,
            proposal: ProposedViewSize(width: allocation.sidebarWidth, height: bounds.height)
        )
        subviews[1].place(
            at: CGPoint(x: bounds.minX + allocation.chatOriginX, y: bounds.minY), anchor: .topLeading,
            proposal: ProposedViewSize(width: chat, height: bounds.height)
        )
        if subviews.count > 2 {
            subviews[2].place(
                at: CGPoint(x: bounds.minX + allocation.chatOriginX + chat, y: bounds.minY), anchor: .topLeading,
                proposal: ProposedViewSize(width: allocation.dockedDetails, height: bounds.height)
            )
        }
    }
}
#endif
