import PalDesign
import SwiftUI

struct MentionNoticeLines: View {
    let tracker: MentionTracker

    var body: some View {
        VStack(spacing: 2) {
            ForEach(tracker.notices) { notice in
                MentionNoticeLine(notice: notice)
            }
        }
        .padding(.horizontal, ChatMetrics.edgeMargin)
        .animation(.easeOut(duration: 0.2), value: tracker.notices)
    }
}

private struct MentionNoticeLine: View {
    let notice: MentionNotice

    private var name: Text {
        Text(verbatim: notice.name).fontWeight(.medium).foregroundStyle(PalTokens.textSecondary)
    }

    private var rest: Text {
        switch notice.kind {
        case .added: Text(" added to this chat · got your message")
        case .offline: Text(" is offline. It will pick this up when it is back.")
        case .failed: Text(" could not be added. Try again.")
        }
    }

    var body: some View {
        (name + rest)
            .font(.ramp(iOS: .caption, mac: .subheadline))
            .foregroundStyle(PalTokens.textTertiary)
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 2)
            .accessibilityIdentifier("mentionNotice-\(notice.botID)")
            .transition(.opacity)
    }
}
