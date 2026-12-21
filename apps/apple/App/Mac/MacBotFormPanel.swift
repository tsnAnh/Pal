#if os(macOS)
import PalDesign
import SwiftUI

struct MacBotFormClose {
    let identifier: String
    var isEnabled = true
    let action: () -> Void
}

struct MacBotFormPanel<Form: View, Footer: View>: View {
    let title: LocalizedStringKey
    var scrolls = false
    var close: MacBotFormClose?
    @ViewBuilder let form: Form
    @ViewBuilder let footer: Footer

    var body: some View {
        VStack(spacing: 0) {
            Text(title)
                .hermesText(.sheetTitle)
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, PalMetrics.macPanelTitleClearance + PalMetrics.macPanelCloseLeadingInset)
                .frame(maxWidth: .infinity, minHeight: 49)
                .accessibilityAddTraits(.isHeader)
            if scrolls {
                ScrollView { form }
                    .scrollIndicators(.never)
            } else {
                form
            }
            PalHairline(color: PalTokens.panelBorder)
            footer
                .padding(.horizontal, 20)
                .padding(.vertical, 14)
        }
        .overlay(alignment: .topLeading) {
            if let close {
                SheetGlassButton(escapes: false, accessibilityIdentifier: close.identifier, action: close.action)
                    .disabled(!close.isEnabled)
                    .padding(.top, PalMetrics.macPanelCloseTopInset)
                    .padding(.leading, PalMetrics.macPanelCloseLeadingInset)
            }
        }
    }
}
#endif
