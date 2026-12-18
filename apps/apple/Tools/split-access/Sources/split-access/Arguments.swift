struct UsageError: Error {
    let message: String
}

struct Arguments {
    let command: String
    private let options: [String: [String]]
    private let flags: Set<String>

    private static let flagNames: Set<String> = ["--dry-run", "--help"]

    init(_ raw: [String]) throws {
        guard let command = raw.first, !command.hasPrefix("--") else { throw UsageError(message: "missing subcommand") }
        self.command = command
        var options = [String: [String]]()
        var flags = Set<String>()
        var index = 1
        while index < raw.count {
            let name = raw[index]
            guard name.hasPrefix("--") else { throw UsageError(message: "unexpected argument \(name)") }
            if Self.flagNames.contains(name) {
                flags.insert(name)
                index += 1
                continue
            }
            guard index + 1 < raw.count, !raw[index + 1].hasPrefix("--") else {
                throw UsageError(message: "\(name) needs a value")
            }
            options[name, default: []].append(raw[index + 1])
            index += 2
        }
        self.options = options
        self.flags = flags
    }

    func flag(_ name: String) -> Bool { flags.contains(name) }

    func values(_ name: String) -> [String] { options[name] ?? [] }

    func value(_ name: String) -> String? { options[name]?.last }

    func required(_ name: String) throws -> String {
        guard let value = value(name) else { throw UsageError(message: "\(name) is required") }
        return value
    }

    func requiredList(_ name: String) throws -> [String] {
        let list = values(name)
        guard !list.isEmpty else { throw UsageError(message: "\(name) is required") }
        return list
    }

    func validate(allowed: Set<String>) throws {
        for name in options.keys where !allowed.contains(name) { throw UsageError(message: "unknown option \(name)") }
        for name in flags where !allowed.contains(name) && name != "--help" {
            throw UsageError(message: "unknown option \(name)")
        }
    }
}
