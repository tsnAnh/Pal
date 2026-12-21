import PalDesign
import SwiftUI

extension SettingsSurface {
    #if os(macOS)
    static let fieldMargin: CGFloat = 0
    static let chipMargin: CGFloat = 0
    #else
    static let fieldMargin = PalMetrics.screenMargin
    static let chipMargin: CGFloat = 22
    #endif
}

struct SettingsRows<Content: View>: View {
    let identifier: String
    @ViewBuilder let content: Content

    var body: some View {
        SettingsCard(identifier: identifier) {
            #if os(macOS)
            Group(subviews: content) { rows in
                ForEach(rows) { row in
                    if row.id != rows.first?.id {
                        PalHairline(color: PalTokens.hairline).padding(.horizontal, SettingsSurface.rowInset)
                    }
                    row
                }
            }
            #else
            content
            #endif
        }
        .environment(\.groupedCardDividers, true)
    }
}

struct SettingsSearchRow: View {
    let prompt: LocalizedStringKey
    @Binding var text: String
    let identifier: String

    var body: some View {
        PalGlassTextField(prompt, text: $text, icon: "magnifyingglass", identifier: identifier, minHeight: minHeight)
            .padding(.horizontal, SettingsSurface.fieldMargin)
    }

    private var minHeight: CGFloat {
        #if os(macOS)
        34
        #else
        44
        #endif
    }
}
