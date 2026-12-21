import Observation
import PalSettings
import SwiftUI

@MainActor
@Observable
final class MemoryImportModel {
    var text = ""
    private(set) var isBusy = false
    private(set) var result: String?
    var failure: String?

    var factCount: Int { MemoryImportFacts.count(in: text) }
    var canImport: Bool { factCount > 0 && !isBusy }

    var buttonTitle: String {
        switch (isBusy, factCount) {
        case (true, _), (_, 0): String(localized: "Import")
        case (_, 1): String(localized: "Import 1 fact")
        default: String(localized: "Import \(factCount) facts")
        }
    }

    func run(api: SettingsAPI) async {
        guard canImport else { return }
        isBusy = true
        defer { isBusy = false }
        do {
            let summary = MemoryImportSummary(try await api.importMemory(text))
            result = summary.text
            if summary.added > 0 { text = "" }
        } catch {
            failure = SettingsFailure(error).message
        }
    }
}
