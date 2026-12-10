import PalBotProfile
import PalDesign
import SwiftUI

struct SendGrantRow: View {
    let model: SendGrantModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SettingsRow.toggle(
                String(localized: "Always allow"),
                subtitle: String(localized: "Send without asking each time"),
                isOn: Binding(get: { model.isOn }, set: { value in Task { await model.set(value) } }),
                accessibilityIdentifier: "sendGrantToggle"
            )
            .disabled(model.isDisabled)
            status
        }
    }

    @ViewBuilder
    private var status: some View {
        if model.phase == .failed {
            Button { Task { await model.load() } } label: { Label("Try again", palIcon: "arrow.clockwise") }
                .glassButtonStyle()
                .padding([.horizontal, .bottom], PalMetrics.screenMargin)
                .accessibilityIdentifier("sendGrantRetry")
        } else if let failure = model.writeFailure {
            Text(failure == .offline
                ? String(localized: "Couldn't reach Pal. Check your connection and try again.")
                : String(localized: "That didn't go through, so nothing changed. Try again."))
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding([.horizontal, .bottom], PalMetrics.screenMargin)
                .accessibilityIdentifier("sendGrantError")
        }
    }
}
