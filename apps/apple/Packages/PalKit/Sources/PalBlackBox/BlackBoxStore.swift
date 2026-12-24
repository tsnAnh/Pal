import Foundation
import PalDiagnostics

public actor BlackBoxStore {
    public static let fileName = "pal-blackbox.json"

    private let fileURL: URL
    private let diagnostics: Diagnostics

    public init(fileURL: URL, diagnostics: Diagnostics = .silent) {
        self.fileURL = fileURL
        self.diagnostics = diagnostics
    }

    public static func cachesURL() -> URL {
        (FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first ?? FileManager.default.temporaryDirectory)
            .appendingPathComponent(fileName)
    }

    public func write(_ snapshot: BlackBoxSnapshot) {
        do {
            let data = try snapshot.encoded()
            try FileManager.default.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try data.write(to: fileURL, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        } catch {
            diagnostics.warning("blackbox", "recording not saved: \(Diagnostics.describe(error))")
        }
    }

    public func load() -> BlackBoxSnapshot? {
        (try? Data(contentsOf: fileURL)).flatMap { try? BlackBoxSnapshot.decode($0) }
    }

    public func clear() {
        try? FileManager.default.removeItem(at: fileURL)
    }
}
