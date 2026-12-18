import PalDesign
import SwiftUI

struct ChatRunHeader: View {
    let speaker: ChatRunSpeaker
    let sentAt: Date?

    @ScaledMetric(relativeTo: .headline) private var avatarSize = ChatMetrics.runAvatarSize

    var body: some View {
        HStack(alignment: .center, spacing: ChatMetrics.runHeaderGap) {
            BotAvatarView(spec: speaker.avatar, size: min(avatarSize, ChatMetrics.runAvatarMaxSize), animated: false)
                .accessibilityHidden(true)
            HStack(alignment: .firstTextBaseline, spacing: ChatMetrics.runHeaderGap) {
                Text(speaker.name)
                    .font(.ramp(iOS: .headline, mac: .headline))
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                if let sentAt {
                    Text(ChatTimestampCache.shared.label(for: sentAt, style: .clock))
                        .font(.ramp(iOS: .caption, mac: .caption))
                        .foregroundStyle(PalTokens.textTertiary)
                        .lineLimit(1)
                        .fixedSize()
                }
            }
        }
        .padding(.bottom, ChatMetrics.runHeaderBottomGap)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .accessibilityIdentifier("chatRunHeader")
    }
}
