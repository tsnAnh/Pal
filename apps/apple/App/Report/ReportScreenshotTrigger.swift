import SwiftUI
#if os(iOS)
import UIKit
#endif

struct ReportScreenshotTrigger: ViewModifier {
    let reports: ReportCenter

    func body(content: Content) -> some View {
        #if os(iOS)
        content.onReceive(NotificationCenter.default.publisher(for: UIApplication.userDidTakeScreenshotNotification)) { _ in
            Task { await reports.screenshotTaken() }
        }
        #else
        content
        #endif
    }
}
