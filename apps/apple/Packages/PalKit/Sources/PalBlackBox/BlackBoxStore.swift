import Foundation
import PalDiagnostics

public actor BlackBoxStore {
    public static let fileName = "pal-blackbox.json"
    public static let crashedFileName = "pal-blackbox-crash.json"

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

    public static func crashedURL(besides fileURL: URL) -> URL {
        fileURL.deletingLastPathComponent().appendingPathComponent(crashedFileName)
    }

    public static func read(_ url: URL) -> BlackBoxSnapshot? {
        (try? Data(contentsOf: url)).flatMap { try? BlackBoxSnapshot.decode($0) }
    }

    public static func write(_ snapshot: BlackBoxSnapshot, to url: URL) throws {
        let data = try snapshot.encoded()
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    public func write(_ snapshot: BlackBoxSnapshot) {
        do {
            try Self.write(snapshot, to: fileURL)
        } catch {
            diagnostics.warning("blackbox", "recording not saved: \(Diagnostics.describe(error))")
        }
    }

    public func load() -> BlackBoxSnapshot? {
        Self.read(fileURL)
    }

    public func clear() {
        try? FileManager.default.removeItem(at: fileURL)
    }

    public func loadCrashed() -> BlackBoxSnapshot? {
        Self.read(Self.crashedURL(besides: fileURL))
    }

    public func clearCrashed() {
        try? FileManager.default.removeItem(at: Self.crashedURL(besides: fileURL))
    }
}
