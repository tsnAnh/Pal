#if os(macOS)
import PalDesign
import SwiftUI

struct MacImportMemoryRow: View {
    let action: () -> Void

    var body: some View {
        SettingsRowGroup(identifier: "speechMemoryImport") {
            Button(action: action) {
                SettingsPlainRow(
                    title: String(localized: "Import memory…"), tile: SettingsRowTile(symbol: "square.and.arrow.down")
                ) {
                    PalIcon("chevron.right", ink: .tertiary)
                        .font(.ramp(iOS: .subheadline, mac: .title3))
                        .accessibilityHidden(true)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("speechMemoryImportRow")
        }
    }
}

struct MacImportMemoryPresenter: ViewModifier {
    let hub: SettingsHub
    @Binding var isPresented: Bool

    @State private var model = MemoryImportModel()

    func body(content: Content) -> some View {
        content
            .macSheet(isPresented: $isPresented, onDismiss: { model = MemoryImportModel() }, size: .form, content: {
                MacImportMemorySheet(model: model, hub: hub) { isPresented = false }
            })
            .memoryImportFailureAlert(model)
    }
}

private struct MacImportMemorySheet: View {
    let model: MemoryImportModel
    let hub: SettingsHub
    let close: () -> Void

    @FocusState private var focused: Bool

    var body: some View {
        SheetChrome(
            title: String(localized: "Import Memory"), accessibilityIdentifier: "importMemorySheet",
            leadingAccessibilityIdentifier: "importMemoryClose", onLeading: close
        ) {
            VStack(spacing: 0) {
                ScrollView {
                    ImportMemoryContent(model: model, focus: $focused)
                        .padding(.horizontal, MacSettingsMetrics.pageInset)
                        .padding(.vertical, 8)
                }
                PalHairline(color: PalTokens.panelBorder)
                footer
            }
        }
        .palEscapePolicy(EscapePolicy(blocking: .inFlight, when: model.isBusy))
        .task { focused = true }
    }

    private var footer: some View {
        HStack(spacing: 7) {
            Spacer(minLength: 0)
            Button("Cancel", action: close)
                .glassButtonStyle()
                .palCancelShortcut()
                .disabled(model.isBusy)
                .accessibilityIdentifier("importMemoryCancel")
            Button {
                focused = false
                Task { await model.run(api: hub.api) }
            } label: {
                HStack(spacing: 6) {
                    if model.isBusy { ProgressView().controlSize(.small) }
                    Text(model.buttonTitle)
                }
            }
            .glassButtonStyle(prominent: true)
            .disabled(!model.canImport)
            .accessibilityIdentifier("importMemoryButton")
        }
        .padding(.trailing, 11)
        .frame(minHeight: 52)
    }
}
#endif
