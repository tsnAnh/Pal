import PalDesign
import PalSettings
import Observation
import SwiftUI

@MainActor
@Observable
final class MemoryImportModel {
    var text = ""
    private(set) var isBusy = false
    private(set) var result: String?
    var failure: String?

    var canImport: Bool { !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !isBusy }

    func run(api: SettingsAPI) async {
        isBusy = true
        defer { isBusy = false }
        do {
            let summary = MemoryImportSummary(try await api.importMemory(text))
            result = summary.text
            if summary.added > 0 { text = "" }
        } catch {
            failure = SettingsFailure(error).message
        }
    }
}

struct ImportMemoryScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @State private var model = MemoryImportModel()
    @FocusState private var focused: Bool
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        SettingsPage(title: "Import Memory", identifier: "importMemoryScreen", back: back) {
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                GroupedCard(accessibilityIdentifier: "importMemoryCard") {
                    PalTextEditor(text: $model.text)
                        .focused($focused)
                        .hermesText(.rowTitle)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                        .frame(minHeight: 180)
                        .padding(.horizontal, PalMetrics.rowInset - 5)
                        .padding(.vertical, 8)
                        .accessibilityIdentifier("importMemoryText")
                        .overlay(alignment: .topLeading) {
                            if model.text.isEmpty {
                                Text("Paste what another assistant remembers about you")
                                    .hermesText(.rowTitle)
                                    .foregroundStyle(Color(theme.palette.sectionCaption))
                                    .padding(.horizontal, PalMetrics.rowInset)
                                    .padding(.vertical, 16)
                                    .allowsHitTesting(false)
                                    .accessibilityHidden(true)
                            }
                        }
                }
                CardFootnote(
                    model.result ?? "One fact per line. Pal removes repeats and skips anything unsafe.",
                    accessibilityIdentifier: "importMemoryFootnote"
                )
            }
            Button {
                focused = false
                Task { await model.run(api: hub.api) }
            } label: {
                HStack(spacing: 6) {
                    if model.isBusy { ProgressView().controlSize(.small) }
                    Text("Import")
                }
            }
            .glassButtonStyle(prominent: true)
            .disabled(!model.canImport || model.isBusy)
            .accessibilityIdentifier("importMemoryButton")
            .frame(maxWidth: .infinity)
        }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(String(localized: "Import Memory"), message: model.failure ?? "", actions: [MacDialogAction("OK", role: .cancel)])
        }
    }
}
