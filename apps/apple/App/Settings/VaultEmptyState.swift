import PalDesign
import SwiftUI

struct VaultEmptyState: View {
    let title: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(spacing: 10) {
            PalIcon("lock", ink: .secondary)
                .font(.title2)
                .frame(width: 52, height: 52)
                .background(PalTokens.control, in: Circle())
                .accessibilityHidden(true)
            Text(title)
                .hermesText(.rowTitle)
                .fontWeight(.semibold)
                .foregroundStyle(Color(theme.palette.textPrimary))
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 30)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("vaultEmptyRow")
    }
}
