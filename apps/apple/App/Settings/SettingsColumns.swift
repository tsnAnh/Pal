import PalDesign
import SwiftUI

struct SettingsTwoColumns<First: View, Second: View>: View {
    var phoneSpacing: CGFloat = PalMetrics.cardGap
    @ViewBuilder let first: First
    @ViewBuilder let second: Second

    var body: some View {
        #if os(macOS)
        HStack(alignment: .top, spacing: SettingsColumnMetrics.gap) {
            VStack(alignment: .leading, spacing: SettingsColumnMetrics.gap) { first }
            VStack(alignment: .leading, spacing: SettingsColumnMetrics.gap) { second }
        }
        #else
        VStack(alignment: .leading, spacing: phoneSpacing) {
            first
            second
        }
        #endif
    }
}

struct SettingsCardGrid<Item: Identifiable, Card: View>: View {
    let items: [Item]
    @ViewBuilder let card: (Item) -> Card

    var body: some View {
        #if os(macOS)
        LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: SettingsColumnMetrics.gap, alignment: .top), count: 2),
            alignment: .leading, spacing: SettingsColumnMetrics.gap
        ) {
            ForEach(items) { card($0) }
        }
        #else
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap + 4) {
            ForEach(items) { card($0) }
        }
        #endif
    }
}

enum SettingsColumnMetrics {
    static let gap: CGFloat = 12
}
