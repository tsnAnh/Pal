import Foundation
import PalReport

extension ReportCenter {
    func openFixed() {
        guard let report = fixedReport else { return }
        showTrack(report.key)
        dismissFixed()
    }

    func restartForFixed() {
        guard updateStaged() else { return }
        restartToUpdate()
    }

    var deviceLine: String {
        "\(environment.device()), Pal \(environment.appVersion) (\(environment.runningBuild()))"
    }
}
