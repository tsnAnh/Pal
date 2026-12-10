import PalBotProfile
import PalDesign
import SwiftUI

struct SlackTurnsRow: View {
    let members: ChatMembersModel
    let name: String

    @State private var draft = 30

    private static let range = 1...1000
    private static let commitDelay = Duration.milliseconds(600)

    private var saved: Int? { members.audience?.memberTurnsPerHour }

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text("Messages per hour").hermesText(.rowTitle).foregroundStyle(PalTokens.textPrimary)
                Text("The most each person can send \(name) in an hour. You are not limited.")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textTertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Stepper(value: $draft, in: Self.range, step: 5) {
                Text("\(draft)").hermesText(.rowValue).foregroundStyle(PalTokens.textSecondary).monospacedDigit()
            }
            .fixedSize()
            .accessibilityIdentifier("slackAudienceTurns")
        }
        .padding(PalMetrics.screenMargin)
        .frame(minHeight: PalMetrics.rowMinimumHeight)
        .onAppear { if let saved { draft = saved } }
        .onChange(of: saved) { _, value in if let value { draft = value } }
        .task(id: draft) {
            guard let saved, draft != saved else { return }
            try? await Task.sleep(for: Self.commitDelay)
            guard !Task.isCancelled else { return }
            await members.setMemberTurnsPerHour(draft)
        }
    }
}
