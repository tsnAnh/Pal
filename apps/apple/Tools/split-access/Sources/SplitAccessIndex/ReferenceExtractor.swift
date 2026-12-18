import Foundation
import IndexStoreDB
import SplitAccessEdit

public enum IndexError: Error, CustomStringConvertible {
    case libraryNotFound(String)
    case storeMissing(String)
    case appRootInvalid(String)
    case loadFailed(String)

    public var description: String {
        switch self {
        case .libraryNotFound(let path): "libIndexStore not found at \(path)"
        case .storeMissing(let path): "index store not found at \(path)"
        case .appRootInvalid(let path): "app root has no App/ directory: \(path)"
        case .loadFailed(let message): message
        }
    }
}

public enum LibIndexStore {
    public static func defaultPath() throws -> String {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/xcrun")
        process.arguments = ["--find", "swift"]
        let pipe = Pipe()
        process.standardOutput = pipe
        try process.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        let swiftPath = (String(data: data, encoding: .utf8) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return URL(fileURLWithPath: swiftPath).deletingLastPathComponent()
            .appendingPathComponent("../lib/libIndexStore.dylib").standardized.path
    }
}

public struct ReferenceExtractor {
    public let appRoot: String
    public let indexRoot: String
    public let libraryPath: String

    public init(appRoot: String, indexRoot: String? = nil, libraryPath: String) throws {
        let resolved = RealPath.resolve(appRoot)
        guard FileManager.default.fileExists(atPath: resolved + "/App") else { throw IndexError.appRootInvalid(appRoot) }
        guard FileManager.default.fileExists(atPath: libraryPath) else { throw IndexError.libraryNotFound(libraryPath) }
        self.appRoot = resolved
        self.indexRoot = indexRoot.map(RealPath.resolve) ?? resolved
        self.libraryPath = libraryPath
    }

    public func references(stores: [String], renames: [String: String] = [:]) throws -> [Reference] {
        let library: IndexStoreLibrary
        do {
            library = try IndexStoreLibrary(dylibPath: libraryPath)
        } catch {
            throw IndexError.loadFailed("cannot load \(libraryPath): \(error)")
        }
        var all = Set<Reference>()
        for store in stores {
            all.formUnion(try references(store: store, library: library))
        }
        return all.map { rename($0, renames) }.sorted()
    }

    private func rename(_ reference: Reference, _ renames: [String: String]) -> Reference {
        var copy = reference
        copy.file = renames[reference.file] ?? reference.file
        copy.defFile = renames[reference.defFile] ?? reference.defFile
        return copy
    }

    private func references(store: String, library: IndexStoreLibrary) throws -> Set<Reference> {
        guard FileManager.default.fileExists(atPath: store) else { throw IndexError.storeMissing(store) }
        let databasePath = NSTemporaryDirectory() + "split-access-\(UUID().uuidString)"
        defer { try? FileManager.default.removeItem(atPath: databasePath) }
        let database: IndexStoreDB
        do {
            database = try IndexStoreDB(
                storePath: store, databasePath: databasePath, library: library, waitUntilDoneInitializing: true
            )
        } catch {
            throw IndexError.loadFailed("cannot open index store \(store): \(error)")
        }
        var cache = [String: DefinitionSite?]()
        var found = Set<Reference>()
        for relative in SourceFiles.list(appRoot: appRoot) {
            for occurrence in database.symbolOccurrences(inFilePath: indexRoot + "/" + relative)
            where occurrence.roles.contains(.reference) && !occurrence.symbol.subKind.isAccessor {
                let usr = occurrence.symbol.usr
                if cache[usr] == nil { cache[usr] = DefinitionSite.find(usr, in: database, appRoot: indexRoot) }
                guard let site = cache[usr] ?? nil, site.file != relative else { continue }
                found.insert(
                    Reference(
                        file: relative, line: occurrence.location.line, column: occurrence.location.utf8Column,
                        symbol: occurrence.symbol.name, usr: usr, kind: String(describing: occurrence.symbol.kind),
                        defFile: site.file, defLine: site.line, defColumn: site.column, defContainer: site.container
                    )
                )
            }
        }
        return found
    }
}

struct DefinitionSite {
    let file: String
    let line: Int
    let column: Int
    let container: String

    static func find(_ usr: String, in database: IndexStoreDB, appRoot: String) -> DefinitionSite? {
        let prefix = appRoot + "/"
        let candidates = database.occurrences(ofUSR: usr, roles: [.definition, .declaration])
        for candidate in candidates where candidate.location.path.hasPrefix(prefix) {
            let relative = String(candidate.location.path.dropFirst(prefix.count))
            guard SourceFiles.isTracked(relative) else { continue }
            let container = candidate.relations.first { $0.roles.contains(.childOf) }?.symbol.name ?? ""
            return DefinitionSite(
                file: relative, line: candidate.location.line, column: candidate.location.utf8Column, container: container
            )
        }
        return nil
    }
}

extension IndexSymbolSubKind {
    var isAccessor: Bool {
        switch self {
        case .accessorGetter, .accessorSetter, .swiftAccessorWillSet, .swiftAccessorDidSet,
            .swiftAccessorAddressor, .swiftAccessorMutableAddressor:
            true
        default:
            false
        }
    }
}
