import PalDesign
import SwiftUI

extension View {
    func pullRequestPresentation() -> some View {
        #if os(iOS)
        modifier(PullRequestPresentation())
        #else
        self
        #endif
    }
}

#if os(iOS)
private struct PullRequestPresentation: ViewModifier {
    @State private var inspection = PullRequestInspection(isSideBySide: false)
    @Environment(\.usesSplitNavigation) private var usesSplit

    func body(content: Content) -> some View {
        content
            .environment(inspection)
            .onChange(of: usesSplit, initial: true) { _, split in inspection.isSideBySide = split }
            .macSheet(item: sheetSelection, size: .form) { selection in
                PullRequestDetailSheet(model: selection.model, url: selection.url)
            }
            .inspector(isPresented: showsInspector) {
                if let selection = inspection.selection {
                    PullRequestDetailStack(model: selection.model, url: selection.url) { inspection.close() }
                        .reportMasked()
                }
            }
    }

    private var sheetSelection: Binding<PullRequestSelection?> {
        Binding(
            get: { usesSplit ? nil : inspection.selection },
            set: { if $0 == nil, !usesSplit { inspection.close() } }
        )
    }

    private var showsInspector: Binding<Bool> {
        Binding(
            get: { usesSplit && inspection.selection != nil },
            set: { if !$0, usesSplit { inspection.close() } }
        )
    }
}
#endif
