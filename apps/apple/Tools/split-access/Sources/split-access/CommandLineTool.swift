import Foundation
import SplitAccessEdit
import SplitAccessIndex

enum ToolFailure: Error {
    case usage(String)
    case environment(String)
}

enum CommandLineTool {
    static let usage = """
        usage: split-access <command> --app-root <apps/apple> [options]
          refs          --store <DataStore>... [--libindexstore PATH] [--renames FILE] [--index-root DIR]
          widen         --store <DataStore>... --modules FILE [--libindexstore PATH] [--renames FILE] [--index-root DIR] [--dry-run]
          widen-errors  --log <xcodebuild log>... [--dry-run]
        exit: 0 ok, 1 reported problem, 2 usage or store error
        """

    static func run(_ raw: [String]) -> Int32 {
        do {
            let arguments = try Arguments(raw)
            if arguments.flag("--help") {
                print(usage)
                return 0
            }
            return try dispatch(arguments)
        } catch let error as UsageError {
            return fail("\(error.message)\n\(usage)")
        } catch let error as ToolFailure {
            switch error {
            case .usage(let message), .environment(let message): return fail(message)
            }
        } catch {
            return fail("\(error)")
        }
    }

    private static func dispatch(_ arguments: Arguments) throws -> Int32 {
        switch arguments.command {
        case "refs":
            try arguments.validate(allowed: ["--app-root", "--store", "--libindexstore", "--renames", "--index-root"])
            return try Commands.refs(arguments)
        case "widen":
            try arguments.validate(
                allowed: ["--app-root", "--store", "--modules", "--libindexstore", "--renames", "--index-root", "--dry-run"]
            )
            return try Commands.widen(arguments)
        case "widen-errors":
            try arguments.validate(allowed: ["--app-root", "--log", "--dry-run"])
            return try Commands.widenErrors(arguments)
        default:
            throw UsageError(message: "unknown subcommand \(arguments.command)")
        }
    }

    static func fail(_ message: String) -> Int32 {
        FileHandle.standardError.write(Data((message + "\n").utf8))
        return 2
    }
}
