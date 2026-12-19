#if os(macOS)
import PalDesign
import SwiftUI

struct MacBotFormPanel<Form: View, Footer: View>: View {
    let title: LocalizedStringKey
    var scrolls = false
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
    }
}
#endif
