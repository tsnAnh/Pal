import PalDesign
import SwiftUI

struct FeedbackScreen: View {
    let connection: ConnectionModel
    let back: () -> Void

    @State private var sharing = false

    var body: some View {
        SettingsPage(title: String(localized: "Send Feedback"), identifier: "feedbackScreen", back: back) {
            SettingsCard(identifier: "feedbackDetailsCard") {
                SettingsValueRow(String(localized: "App"), value: AppVersion.display, identifier: "feedbackApp")
                SettingsValueRow(String(localized: "System"), value: "\(DeviceInfo.systemName) \(DeviceInfo.systemVersion)", identifier: "feedbackSystem")
                SettingsValueRow(String(localized: "Device"), value: DeviceInfo.model, identifier: "feedbackDevice")
            }
            SettingsFootnote(
                String(localized: "These details go into your message so the problem is easier to find. Nothing else is shared."),
                identifier: "feedbackFootnote"
            )
            Button { sharing = true } label: { Text("Send Feedback") }
                .glassButtonStyle(prominent: true)
                .frame(maxWidth: .infinity)
                .accessibilityIdentifier("feedbackSendButton")
        }
        .shareSheet(isPresented: $sharing) { [FeedbackReport.text(connection: connection)] }
    }
}
