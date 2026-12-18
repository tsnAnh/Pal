import Foundation

public protocol SourceReader {
    var files: [String] { get }
    func text(of file: String) -> String?
}

public struct DictionarySources: SourceReader {
    private let storage: [String: String]

    public init(_ storage: [String: String]) {
        self.storage = storage
    }

    public var files: [String] { storage.keys.sorted() }

    public func text(of file: String) -> String? { storage[file] }
}

public struct DiskSources: SourceReader {
    public let appRoot: String

    public init(appRoot: String) {
        self.appRoot = appRoot
    }

    public var files: [String] { SourceFiles.list(appRoot: appRoot) }

    public func text(of file: String) -> String? {
        try? String(contentsOfFile: appRoot + "/" + file, encoding: .utf8)
    }

    public func write(_ contents: [String: String]) throws {
        for (file, text) in contents {
            try text.write(toFile: appRoot + "/" + file, atomically: true, encoding: .utf8)
        }
    }
}

public enum SourceFiles {
    public static func isTracked(_ relative: String) -> Bool {
        (relative.hasPrefix("App/") || relative.hasPrefix("Tests/")) && relative.hasSuffix(".swift")
            && !relative.contains("/.build/")
    }

    public static func list(appRoot: String) -> [String] {
        var result = [String]()
        for top in ["App", "Tests"] {
            let base = appRoot + "/" + top
            guard let walker = FileManager.default.enumerator(atPath: base) else { continue }
            for case let entry as String in walker where isTracked(top + "/" + entry) {
                result.append(top + "/" + entry)
            }
        }
        return result.sorted()
    }
}
