import Foundation

#if os(macOS)
import AppKit

enum DocumentActions {
    @MainActor
    static func save(_ data: Data, suggestedName: String) {
        let panel = NSSavePanel()
        panel.canCreateDirectories = true
        panel.nameFieldStringValue = FileSaver.safeName(suggestedName)
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try data.write(to: url, options: .atomic)
        } catch {
            PalAlert.notice(String(localized: "The file couldn't be saved."))
        }
    }
}
#else
enum DocumentActions {
    @MainActor
    static func save(_ data: Data, suggestedName: String) {
        let name = FileSaver.safeName(suggestedName)
        Task {
            do {
                let url = try await Task.detached(priority: .userInitiated) { try stage(data, name: name) }.value
                SharePresenter.present(items: [url]) { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
            } catch {
                SharePresenter.alert(title: String(localized: "The file couldn't be saved."), message: "")
            }
        }
    }

    private nonisolated static func stage(_ data: Data, name: String) throws -> URL {
        let directory = FileManager.default.temporaryDirectory.appending(path: "document-save-\(UUID().uuidString)", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let url = directory.appending(path: name, directoryHint: .notDirectory)
        try data.write(to: url, options: .atomic)
        return url
    }
}
#endif
