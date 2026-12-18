import Foundation

struct BuildDiagnostic: Hashable {
    let file: String
    let line: Int
    let column: Int
    let isInitializer: Bool
}

enum BuildLogParser {
    private static let witnessMarkers = [
        "must be as accessible as its enclosing type because it matches a requirement",
        "must be declared package because it matches a requirement",
    ]

    static func parse(_ logs: [String], appRoot: String) -> [BuildDiagnostic] {
        let located = /^(.+?):(\d+):(\d+): (error|note|warning): (.*)$/
        var result = [BuildDiagnostic]()
        var pendingInitializer: Bool?
        for log in logs {
            for rawLine in log.split(whereSeparator: \.isNewline) {
                guard let match = try? located.wholeMatch(in: rawLine) else { continue }
                guard let diagnostic = relative(String(match.1), line: match.2, column: match.3, appRoot: appRoot) else {
                    pendingInitializer = nil
                    continue
                }
                let kind = String(match.4)
                let message = String(match.5)
                if kind == "note", let isInitializer = pendingInitializer, message.hasSuffix("declared here") {
                    result.append(diagnostic.with(isInitializer: isInitializer))
                    pendingInitializer = nil
                } else if kind == "error" {
                    pendingInitializer = nil
                    if message.contains("is inaccessible due to 'internal' protection level") {
                        pendingInitializer = message.contains("initializer")
                    } else if witnessMarkers.contains(where: message.contains) {
                        result.append(diagnostic)
                    }
                }
            }
        }
        var seen = Set<BuildDiagnostic>()
        return result.filter { seen.insert($0).inserted }
    }

    private static func relative(_ path: String, line: Substring, column: Substring, appRoot: String) -> BuildDiagnostic? {
        guard let lineNumber = Int(line), let columnNumber = Int(column) else { return nil }
        let prefix = appRoot.hasSuffix("/") ? appRoot : appRoot + "/"
        var normalized = path
        if !normalized.hasPrefix(prefix) { normalized = RealPath.resolve(path) }
        guard normalized.hasPrefix(prefix) else { return nil }
        let relative = String(normalized.dropFirst(prefix.count))
        guard relative.hasPrefix("App/"), SourceFiles.isTracked(relative) else { return nil }
        return BuildDiagnostic(file: relative, line: lineNumber, column: columnNumber, isInitializer: false)
    }
}

extension BuildDiagnostic {
    func with(isInitializer: Bool) -> BuildDiagnostic {
        BuildDiagnostic(file: file, line: line, column: column, isInitializer: isInitializer)
    }
}
