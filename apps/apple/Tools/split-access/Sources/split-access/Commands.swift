import Foundation
import SplitAccessEdit
import SplitAccessIndex

enum Commands {
    static func refs(_ arguments: Arguments) throws -> Int32 {
        let references = try extract(arguments)
        try emit(references)
        return 0
    }

    static func widen(_ arguments: Arguments) throws -> Int32 {
        let appRoot = try resolvedAppRoot(arguments)
        let modules = try loadModules(try arguments.required("--modules"), appRoot: appRoot)
        let references = try extract(arguments)
        let sources = DiskSources(appRoot: appRoot)
        let result = Widener(modules: modules).run(sources: sources, references: references)
        if !arguments.flag("--dry-run") { try sources.write(result.contents) }
        try emit(result.summary)
        return report(result.summary.problems)
    }

    static func widenErrors(_ arguments: Arguments) throws -> Int32 {
        let appRoot = try resolvedAppRoot(arguments)
        let logs = try arguments.requiredList("--log").map { path -> String in
            guard let text = try? String(contentsOfFile: path, encoding: .utf8) else {
                throw ToolFailure.environment("cannot read log \(path)")
            }
            return text
        }
        let sources = DiskSources(appRoot: appRoot)
        let result = ErrorWidener(appRoot: appRoot).run(sources: sources, logs: logs)
        if !arguments.flag("--dry-run") { try sources.write(result.contents) }
        try emit(result.summary)
        return report(result.summary.problems)
    }

    private static func extract(_ arguments: Arguments) throws -> [Reference] {
        let appRoot = try resolvedAppRoot(arguments)
        let stores = try arguments.requiredList("--store")
        let library = try arguments.value("--libindexstore") ?? LibIndexStore.defaultPath()
        let renames = try arguments.value("--renames").map(loadRenames) ?? [:]
        do {
            let extractor = try ReferenceExtractor(appRoot: appRoot, indexRoot: arguments.value("--index-root"), libraryPath: library)
            return try extractor.references(stores: stores, renames: renames)
        } catch let error as IndexError {
            throw ToolFailure.environment(error.description)
        }
    }

    private static func resolvedAppRoot(_ arguments: Arguments) throws -> String {
        let root = RealPath.resolve(try arguments.required("--app-root"))
        guard FileManager.default.fileExists(atPath: root + "/App") else {
            throw ToolFailure.environment("app root has no App/ directory: \(root)")
        }
        return root
    }

    private static func loadModules(_ path: String, appRoot: String) throws -> ModuleMap {
        guard let data = FileManager.default.contents(atPath: path) else {
            throw ToolFailure.environment("cannot read modules file \(path)")
        }
        let modules: ModuleMap
        do {
            modules = try ModuleMap.decode(data)
        } catch {
            throw ToolFailure.environment("invalid modules file \(path): \(error)")
        }
        let missing = modules.modules.keys.sorted().filter {
            !FileManager.default.fileExists(atPath: appRoot + "/" + $0)
        }
        guard missing.isEmpty else {
            throw ToolFailure.environment("modules file lists missing sources: \(missing.joined(separator: ", "))")
        }
        return modules
    }

    private static func loadRenames(_ path: String) throws -> [String: String] {
        guard let data = FileManager.default.contents(atPath: path),
              let renames = try? JSONDecoder().decode([String: String].self, from: data)
        else {
            throw ToolFailure.environment("cannot read renames file \(path)")
        }
        return renames
    }

    private static func emit(_ value: some Encodable) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        let data = try encoder.encode(value)
        FileHandle.standardOutput.write(data + Data("\n".utf8))
    }

    private static func report(_ problems: [String]) -> Int32 {
        for problem in problems { FileHandle.standardError.write(Data((problem + "\n").utf8)) }
        return problems.isEmpty ? 0 : 1
    }
}
