import PalConnect
import PalDesign
import SwiftUI

struct ConnectConnectedMark: View {
    var title = String(localized: "Connected")

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(Color.green)
                .frame(width: 6, height: 6)
                .accessibilityHidden(true)
            Text(title)
        }
        .font(ConnectMetrics.statusFont)
        .foregroundStyle(PalTokens.textSecondary)
        .lineLimit(1)
        .fixedSize()
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Text("Connected"))
    }
}

struct ConnectCapsule: View {
    let state: ConnectRowState
    let identifier: String
    var title: String?
    var isProminent = false
    let perform: () -> Void

    var body: some View {
        switch state {
        case .connected:
            Button(action: perform) { ConnectConnectedMark() }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(verbatim: state.actionTitle ?? ""))
                .accessibilityIdentifier(identifier)
        case .connect, .setUp, .needsAttention, .notAllowed:
            Button(action: perform) { Text(verbatim: (state == .connect ? title : nil) ?? state.actionTitle ?? "") }
                .glassButtonStyle(prominent: isProminent && state == .connect)
                .accessibilityIdentifier(identifier)
        case .waiting:
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text("Connecting")
            }
            .font(ConnectMetrics.statusFont)
            .foregroundStyle(PalTokens.textSecondary)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier(identifier)
        case .unavailable:
            EmptyView()
        }
    }
}

struct ConnectOpenMark: View {
    let state: ConnectRowState

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if case .needsAttention = state {
            Text("Needs sign-in")
                .font(ConnectMetrics.statusFont)
                .foregroundStyle(Color(theme.palette.destructive))
                .lineLimit(1)
                .fixedSize()
        } else {
            ConnectConnectedMark()
        }
    }
}

extension ConnectRowState {
    var showsOpenMark: Bool {
        switch self {
        case .connected, .needsAttention: true
        default: false
        }
    }
}

extension ConnectApp {
    var capsuleTitle: String? { isOnePassword ? String(localized: "Connect", table: "OnePassword") : nil }
}
