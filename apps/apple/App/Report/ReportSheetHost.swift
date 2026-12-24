import PalDesign
import SwiftUI

struct ReportSheetRoot: View {
    let center: ReportCenter
    let sheet: ReportCenter.Sheet

    var body: some View {
        content
        #if os(iOS)
            .modifier(ReportPhoneStack())
        #endif
    }

    @ViewBuilder
    private var content: some View {
        switch sheet {
        case .form(let model): ReportFormView(model: model, center: center)
        case .track(let key): ReportTrackView(center: center, key: key)
        }
    }
}

#if os(iOS)
private struct ReportPhoneStack: ViewModifier {
    func body(content: Content) -> some View {
        NavigationStack {
            content.environment(\.sheetChromeHostedInNavigation, true)
        }
    }
}
#endif

struct ReportSheetHost: ViewModifier {
    let center: ReportCenter
    var eligible = true

    @State private var shown: ReportCenter.Sheet?
    #if os(macOS)
    @Environment(\.appearsActive) private var appearsActive
    @State private var claimed = false
    #endif

    private var isPresented: Binding<Bool> {
        Binding(
            get: { presents },
            set: { if !$0 { center.sheet = nil } }
        )
    }

    private var presents: Bool {
        #if os(macOS)
        eligible && claimed && center.sheet != nil
        #else
        eligible && center.sheet != nil
        #endif
    }

    func body(content: Content) -> some View {
        host(content)
            .onChange(of: center.sheet, initial: true) { _, sheet in
                if let sheet { shown = sheet }
            }
        #if os(macOS)
            .onChange(of: center.sheet != nil, initial: true) { _, open in
                claimed = open && (claimed || appearsActive)
            }
        #endif
    }

    @ViewBuilder
    private func host(_ content: Content) -> some View {
        #if os(macOS)
        content.macSheet(isPresented: isPresented, size: .form) {
            if let sheet = center.sheet ?? shown { ReportSheetRoot(center: center, sheet: sheet) }
        }
        #else
        content.sheet(isPresented: isPresented) {
            if let sheet = center.sheet ?? shown {
                ReportSheetRoot(center: center, sheet: sheet)
                    .presentationDetents(detents(for: sheet))
                    .presentationDragIndicator(.visible)
            }
        }
        #endif
    }

    #if os(iOS)
    private func detents(for sheet: ReportCenter.Sheet) -> Set<PresentationDetent> {
        if case .track = sheet { return [.medium, .large] }
        return [.large]
    }
    #endif
}

extension View {
    func reportSheetHost(_ center: ReportCenter?, eligible: Bool = true) -> some View {
        modifier(OptionalReportSheetHost(center: center, eligible: eligible))
    }
}

private struct OptionalReportSheetHost: ViewModifier {
    let center: ReportCenter?
    let eligible: Bool

    func body(content: Content) -> some View {
        if let center {
            content.modifier(ReportSheetHost(center: center, eligible: eligible))
        } else {
            content
        }
    }
}
