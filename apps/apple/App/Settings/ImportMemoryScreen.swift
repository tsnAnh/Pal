import PalDesign
import SwiftUI

struct ImportMemoryContent: View {
    let model: MemoryImportModel
    let focus: FocusState<Bool>.Binding

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
            ImportMemoryHero(description: model.result ?? String(localized: "One fact per line. Pal removes repeats and skips anything unsafe."))
            SettingsRowGroup(identifier: "importMemoryCard") {
                PalTextEditor(text: $model.text)
                    .accessibilityIdentifier("importMemoryText")
                    .focused(focus)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .frame(minHeight: ImportMemoryMetrics.editorMinHeight)
                    .padding(.horizontal, SettingsSurface.rowInset - 5)
                    .padding(.vertical, 8)
                    .overlay(alignment: .topLeading) {
                        if model.text.isEmpty {
                            Text("Paste what another assistant remembers about you")
                                .hermesText(.rowTitle)
                                .foregroundStyle(Color(theme.palette.sectionCaption))
                                .padding(.horizontal, SettingsSurface.rowInset)
                                .padding(.vertical, 16)
                                .allowsHitTesting(false)
                                .accessibilityHidden(true)
                        }
                    }
                    .disabled(model.isBusy)
                    .opacity(model.isBusy ? 0.6 : 1)
            }
        }
    }
}

enum ImportMemoryMetrics {
    #if os(macOS)
    static let editorMinHeight: CGFloat = 140
    #else
    static let editorMinHeight: CGFloat = 180
    #endif
}

private struct ImportMemoryHero: View {
    let description: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        #if os(macOS)
        HStack(alignment: .top, spacing: 12) {
            PalIconTile("square.and.arrow.down", size: 56)
            texts(alignment: .leading)
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        #else
        VStack(spacing: 12) {
            PalIconTile("square.and.arrow.down", size: 56)
            texts(alignment: .center)
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, PalMetrics.screenMargin)
        #endif
    }

    private func texts(alignment: HorizontalAlignment) -> some View {
        VStack(alignment: alignment, spacing: 4) {
            Text("Bring what another assistant knows")
                .hermesText(.rowTitle)
                .fontWeight(.semibold)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .multilineTextAlignment(alignment == .leading ? .leading : .center)
            Text(description)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .multilineTextAlignment(alignment == .leading ? .leading : .center)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("importMemoryFootnote")
        }
        .frame(maxWidth: .infinity, alignment: alignment == .leading ? .leading : .center)
    }
}

extension View {
    func memoryImportFailureAlert(_ model: MemoryImportModel) -> some View {
        macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(String(localized: "Import Memory"), message: model.failure ?? "", actions: [MacDialogAction("OK", role: .cancel)])
        }
    }
}

struct ImportMemoryScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @State private var model = MemoryImportModel()
    @FocusState private var focused: Bool

    var body: some View {
        SettingsPage(title: String(localized: "Import Memory"), identifier: "importMemoryScreen", back: back) {
            ImportMemoryContent(model: model, focus: $focused)
        }
        .sheetBottomAction(keyboardUp: focused) {
            SheetBottomButton(
                model.buttonTitle, isBusy: model.isBusy, isEnabled: model.canImport, accessibilityIdentifier: "importMemoryButton"
            ) {
                focused = false
                Task { await model.run(api: hub.api) }
            }
        }
        .memoryImportFailureAlert(model)
    }
}
