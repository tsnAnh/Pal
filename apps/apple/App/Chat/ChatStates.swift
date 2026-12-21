import PalDesign
import SwiftUI

struct NewChatIntro: View {
    let bot: BotRow
    let mood: AvatarMood
    let suggestion: String
    let send: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            BotAvatarView(spec: bot.spec, size: 56, mood: mood)
                .accessibilityHidden(true)
            VStack(spacing: 4) {
                Text(bot.displayName)
                    .hermesText(.chatBody)
                    .fontWeight(.semibold)
                    .foregroundStyle(PalTokens.textPrimary)
                Text("Ask for anything. You'll see each step here while \(bot.displayName) works.")
                    .hermesText(.chatStatus)
                    .foregroundStyle(PalTokens.textSecondary)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 280)
            }
            Button(suggestion, action: send)
                .glassButtonStyle()
                .padding(.top, 4)
                .accessibilityHint(Text("Sends this message"))
                .accessibilityIdentifier("newChatSuggestion")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("newChatIntro")
    }
}

struct ComposerNotice: View {
    let text: String
    let dismiss: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            PalIcon("exclamationmark.circle", ink: .secondary)
                .font(.ramp(iOS: .caption, mac: .callout, weight: .medium))
                .accessibilityHidden(true)
            Text(text)
                .hermesText(.timestamp)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("composerNoticeText")
            Button(action: dismiss) {
                PalIcon("xmark", ink: .secondary)
                    .font(.ramp(iOS: .caption2, mac: .subheadline, weight: .semibold))
                    .frame(width: ChatMetrics.minimumHitTarget, height: ChatMetrics.minimumHitTarget)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text("Dismiss"))
            .accessibilityIdentifier("composerNoticeDismiss")
        }
        .foregroundStyle(PalTokens.textSecondary)
        .padding(.leading, 8)
        .frame(minHeight: ChatMetrics.minimumHitTarget)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("composerNotice")
    }
}

extension EnvironmentValues {
    @Entry var chatAccent: BotAccent?
}

struct ChatLoadingSkeleton: View {
    private static let firstReply: [CGFloat] = [0.94, 0.88, 0.62]
    private static let secondReply: [CGFloat] = [0.9, 0.96, 0.84, 0.4]

    private var barHeight: CGFloat { PlatformVariant.pick(mac: 12, iOS: 14) }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text("Loading messages")
                    .font(.ramp(iOS: .caption, mac: .caption))
                    .foregroundStyle(PalTokens.textTertiary)
            }
            .frame(maxWidth: .infinity)
            .padding(.bottom, ChatMetrics.senderSwitchGap)
            reply(Self.firstReply)
            bar(fraction: 0.46, height: PlatformVariant.pick(mac: 36, iOS: 40), radius: ChatMetrics.bubbleRadius, edge: .trailing)
                .padding(.top, ChatMetrics.senderSwitchGap)
            reply(Self.secondReply)
                .padding(.top, ChatMetrics.senderSwitchGap)
        }
        .padding(.top, ChatMetrics.senderSwitchGap)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("Loading messages"))
        .accessibilityIdentifier("chatLoading")
    }

    private func reply(_ lines: [CGFloat]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Circle().fill(PalTokens.hover).frame(width: ChatMetrics.runAvatarSize, height: ChatMetrics.runAvatarSize)
                RoundedRectangle(cornerRadius: 6, style: .continuous).fill(PalTokens.hover).frame(width: 96, height: barHeight)
            }
            ForEach(lines.indices, id: \.self) { index in
                bar(fraction: lines[index], height: barHeight, radius: 6)
            }
        }
    }

    private func bar(fraction: CGFloat, height: CGFloat, radius: CGFloat, edge: HorizontalEdge = .leading) -> some View {
        FractionOfWidth(fraction: fraction, edge: edge) {
            RoundedRectangle(cornerRadius: radius, style: .continuous)
                .fill(PalTokens.hover)
                .frame(height: height)
        }
    }
}

private struct FractionOfWidth: Layout {
    let fraction: CGFloat
    let edge: HorizontalEdge

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? 0
        let child = ProposedViewSize(width: width * fraction, height: proposal.height)
        return CGSize(width: width, height: subviews.map { $0.sizeThatFits(child).height }.max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let width = bounds.width * fraction
        let origin = CGPoint(x: edge == .leading ? bounds.minX : bounds.maxX - width, y: bounds.minY)
        for subview in subviews {
            subview.place(at: origin, proposal: ProposedViewSize(width: width, height: bounds.height))
        }
    }
}

struct ChatOfflineCard: View {
    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous) }

    var body: some View {
        content
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(PalTokens.elevated, in: shape)
            .overlay(shape.strokeBorder(PalTokens.borderStrong, lineWidth: 1))
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("reconnectingIndicator")
    }

    @ViewBuilder
    private var content: some View {
        #if os(macOS)
        HStack(alignment: .top, spacing: 12) {
            icon
            VStack(alignment: .leading, spacing: 2) {
                title(String(localized: "Can't reach your server"))
                detail(String(localized: "Pal keeps trying. Messages you write now will send when it's back."))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            ProgressView().controlSize(.small)
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 16)
        #else
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                icon
                title(String(localized: "You're offline"))
                Spacer(minLength: 0)
                ProgressView().controlSize(.small)
            }
            detail(String(localized: "Pal can't reach your server and keeps trying. Messages you write now will send when you're back."))
        }
        .padding(16)
        #endif
    }

    private var icon: some View {
        PalIcon("wifi.slash", ink: .destructive)
            .font(.ramp(iOS: .body, mac: .body))
            .accessibilityHidden(true)
    }

    private func title(_ text: String) -> some View {
        Text(text)
            .font(.ramp(iOS: .headline, mac: .headline))
            .foregroundStyle(PalTokens.textPrimary)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func detail(_ text: String) -> some View {
        Text(text)
            .font(.ramp(iOS: .subheadline, mac: .body))
            .foregroundStyle(PalTokens.textSecondary)
            .fixedSize(horizontal: false, vertical: true)
    }
}
