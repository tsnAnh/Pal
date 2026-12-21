import PalConnect
import PalDesign
import SwiftUI

struct AppsFailure: View {
    let retry: () -> Void

    private let status = SetupStatus(code: "offline")

    var body: some View {
        HStack(spacing: 12) {
            PalIcon("exclamationmark.triangle", ink: .destructive)
                .font(.title3)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(status.title)
                    .font(AppsMetrics.sectionTitleFont)
                    .foregroundStyle(PalTokens.textPrimary)
                    .accessibilityIdentifier("connectAppsUnavailableTitle")
                Text(status.reason)
                    .font(AppsMetrics.sideFont)
                    .foregroundStyle(PalTokens.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("connectAppsUnavailableReason")
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Button(action: retry) { Text(status.actionTitle) }
                .glassButtonStyle()
                .accessibilityIdentifier("connectAppsUnavailableAction")
        }
        .padding(14)
        .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: AppsMetrics.listRadius, style: .continuous))
        .padding(.horizontal, AppsMetrics.margin)
        .padding(.top, AppsMetrics.sectionTop)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectAppsUnavailableBlock")
    }
}
