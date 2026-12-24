import PalDesign
import SwiftUI

struct FeedbackScreen: View {
    let connection: ConnectionModel
    let back: () -> Void

    @Environment(ReportCenter.self) private var reports: ReportCenter?
    @State private var sharing = false

    var body: some View {
        if let reports, reports.isAvailable {
            reportsPage(reports)
        } else {
            shareFeedbackPage
        }
    }

    private var shareFeedbackPage: some View {
        SettingsPage(title: String(localized: "Send Feedback"), identifier: "feedbackScreen", backText: String(localized: "Settings"), back: back) {
            SettingsCard(identifier: "feedbackDetailsCard") {
                SettingsValueRow(String(localized: "App"), value: AppVersion.display, identifier: "feedbackApp")
                SettingsValueRow(String(localized: "System"), value: "\(DeviceInfo.systemName) \(DeviceInfo.systemVersion)", identifier: "feedbackSystem")
                SettingsValueRow(String(localized: "Device"), value: DeviceInfo.marketingName, identifier: "feedbackDevice")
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

    @ViewBuilder
    private func reportsPage(_ reports: ReportCenter) -> some View {
        #if os(macOS)
        SettingsPage(
            title: String(localized: "Send Feedback"), identifier: "feedbackScreen", backText: String(localized: "Settings"), back: back,
            trailing: {
                Button(ReportCopy.formTitle) { reports.beginReport() }
                    .glassButtonStyle(prominent: true)
                    .accessibilityIdentifier("reportBegin")
            },
            content: { ReportListView(center: reports) }
        )
        #else
        SettingsPage(title: String(localized: "Send Feedback"), identifier: "feedbackScreen", backText: String(localized: "Settings"), back: back) {
            ReportListView(center: reports)
        }
        .sheetBottomAction(keyboardUp: false) {
            ReportActionBar(actions: [
                ReportAction(title: ReportCopy.formTitle, identifier: "reportBegin", prominent: true) { reports.beginReport() }
            ])
        }
        #endif
    }
}
