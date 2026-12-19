import PalDesign
import PalRoster
import SwiftUI

struct ActivityGlyph {
    let systemName: String
    let color: Color
    let label: LocalizedStringKey
}

extension BotActivity {
    var avatarMood: AvatarMood {
        switch self {
        case .working: .work
        case .offline, .idle, .needsInput: .idle
        }
    }

    var avatarOpacity: Double {
        self == .offline ? 0.45 : 1
    }

    var glyph: ActivityGlyph? {
        switch self {
        case .needsInput: ActivityGlyph(systemName: "checklist", color: .secondary, label: "Waiting for your answer")
        case .offline, .idle, .working: nil
        }
    }
}

extension BotActivity {
    var statusTitle: LocalizedStringKey {
        switch self {
        case .offline: "Offline"
        case .idle: "Online"
        case .working: "Working"
        case .needsInput: "Waiting for your answer"
        }
    }
}

struct BotStatusLine: View {
    let activity: BotActivity

    @Environment(\.hermesTheme) private var theme
    @ScaledMetric(relativeTo: .subheadline) private var dot: CGFloat = 6

    var body: some View {
        HStack(spacing: 4) {
            Circle()
                .fill(activity == .offline ? PalTokens.textTertiary : Color(theme.palette.workingDot))
                .frame(width: dot, height: dot)
            Text(activity.statusTitle)
                .font(.subheadline)
                .foregroundStyle(PalTokens.textSecondary)
                .lineLimit(1)
        }
    }
}
