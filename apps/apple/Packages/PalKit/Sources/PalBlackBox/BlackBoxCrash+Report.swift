import Foundation

extension BlackBoxCrash {
    public static let minimumFreezeMs = 2_000
    static let maxThreads = 40
    public static let crashedFrameLimit = 128
    public static let otherFrameLimit = 24
    static let symbolLimit = 200
    public static let reasonLimit = 200
    static let nameLimit = 64

    static let readableReasons: Set<String> = [
        "NSRangeException", "NSInvalidArgumentException", "NSInternalInconsistencyException", "NSGenericException",
    ]
    static let reportedTerminations: Set<String> = ["memory_limit", "memory_pressure", "thermal", "cpu"]

    public init?(report: [String: Any]) {
        guard let crash = report["crash"] as? [String: Any], let error = crash["error"] as? [String: Any] else { return nil }
        let meta = report["report"] as? [String: Any] ?? [:]
        let occurredAt = Self.date(meta["timestamp"] as? String) ?? Date(timeIntervalSince1970: 0)

        let hang = error["hang"] as? [String: Any]
        var kind = Kind.crash
        var freezeMs: Int?
        var recovered: Bool?
        var termination: String?
        if let hang {
            kind = .freeze
            freezeMs = Self.milliseconds(hang)
            recovered = hang["hang_recovered"] as? Bool ?? false
            guard let freezeMs, freezeMs >= Self.minimumFreezeMs else { return nil }
        } else if (error["type"] as? String) == "termination" {
            kind = .termination
            guard let reason = error["termination_reason"] as? String, Self.reportedTerminations.contains(reason) else { return nil }
            termination = reason
        }

        let signal = (error["signal"] as? [String: Any])?["name"] as? String
        let mach = (error["mach"] as? [String: Any])?["exception_name"] as? String
        let exceptionName = ((error["nsexception"] as? [String: Any])?["name"] as? String)
            ?? ((error["cpp_exception"] as? [String: Any])?["name"] as? String)
        let rawReason = (error["reason"] as? String) ?? Self.crashMessage(report)
        let cause = Cause(
            signal: signal.map { Self.sanitized($0, limit: Self.nameLimit) },
            machException: mach.map { Self.sanitized($0, limit: Self.nameLimit) },
            exceptionName: exceptionName.map { Self.sanitized($0, limit: Self.nameLimit) },
            reason: Self.readableReason(rawReason, exception: exceptionName),
            reasonLength: rawReason?.count,
            termination: termination
        )

        var images: [Image] = []
        let source = (report["binary_images"] as? [[String: Any]]) ?? []
        let threads = Self.threads(crash["threads"] as? [[String: Any]] ?? [], images: source, into: &images)
        self.init(
            kind: kind, occurredAt: occurredAt, freezeMs: freezeMs, recovered: recovered, cause: cause,
            environment: Self.environment(report), processStartedAt: Self.processStart(report), threadCount: (crash["threads"] as? [Any])?.count ?? 0,
            threads: threads, images: images
        )
    }

    static func readableReason(_ raw: String?, exception: String?) -> String? {
        guard let raw, !raw.isEmpty else { return nil }
        let swiftMessage = raw.contains("Fatal error:") || raw.contains("Swift runtime failure:")
        guard swiftMessage || exception.map(readableReasons.contains) == true else { return nil }
        return scrubbed(raw)
    }

    public static func scrubbed(_ raw: String) -> String? {
        var text = raw
        for (pattern, replacement) in scrubPatterns {
            text = pattern.stringByReplacingMatches(
                in: text, range: NSRange(text.startIndex..., in: text), withTemplate: replacement
            )
        }
        text = String(text.unicodeScalars.map { $0.properties.generalCategory == .control ? " " : Character($0) }.prefix(reasonLimit))
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    private static let scrubPatterns: [(NSRegularExpression, String)] = [
        (#""[^"]*"|“[^”]*”|`[^`]*`|(?<![A-Za-z])'[^']*'"#, "<text>"),
        (#"(?i)\b(bearer|token|password|passwd|secret|api[_-]?key|authorization)\b\s*[:=]?\s*\S+"#, "<secret>"),
        (#"[A-Za-z0-9_\-+=]{24,}"#, "<secret>"),
    ].compactMap { source, replacement in (try? NSRegularExpression(pattern: source)).map { ($0, replacement) } }

    static func sanitized(_ raw: String, limit: Int) -> String {
        String(raw.unicodeScalars.prefix(limit).map { scalar in
            scalar.isASCII && (scalar.properties.isAlphabetic || ("0"..."9").contains(scalar) || ":_.-+ ".unicodeScalars.contains(scalar))
                ? Character(scalar) : "_"
        })
    }

    private static func crashMessage(_ report: [String: Any]) -> String? {
        let images = report["binary_images"] as? [[String: Any]] ?? []
        return images.lazy.compactMap { $0["crash_info_message"] as? String }.first
    }

    private static func milliseconds(_ hang: [String: Any]) -> Int? {
        guard let start = (hang["hang_start_nanos"] as? NSNumber)?.uint64Value,
              let end = (hang["hang_end_nanos"] as? NSNumber)?.uint64Value, end >= start
        else { return nil }
        return Int((end - start) / 1_000_000)
    }

    private static func date(_ iso: String?) -> Date? {
        guard let iso else { return nil }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.date(from: iso) ?? ISO8601DateFormatter().date(from: iso)
    }

    private static func processStart(_ report: [String: Any]) -> Date? {
        let nanos = ((report["system"] as? [String: Any])?["process_start_wall_clock_ns"] as? NSNumber)?.doubleValue
        return nanos.map { Date(timeIntervalSince1970: $0 / 1_000_000_000) }
    }

    private static func environment(_ report: [String: Any]) -> Environment {
        let system = report["system"] as? [String: Any] ?? [:]
        let stats = system["application_stats"] as? [String: Any] ?? [:]
        let memory = system["app_memory"] as? [String: Any]
        return Environment(
            appVersion: (system["CFBundleShortVersionString"] as? String).map { sanitized($0, limit: nameLimit) },
            appBuild: (system["CFBundleVersion"] as? String).map { sanitized($0, limit: nameLimit) },
            os: (system["system_name"] as? String).map { sanitized($0, limit: nameLimit) },
            osVersion: (system["system_version"] as? String).map { sanitized($0, limit: nameLimit) },
            machine: (system["machine"] as? String).map { sanitized($0, limit: nameLimit) },
            foreground: stats["application_in_foreground"] as? Bool,
            secondsSinceLaunch: ((stats["active_time_since_launch"] as? NSNumber)?.doubleValue)
                .map { $0 + ((stats["background_time_since_launch"] as? NSNumber)?.doubleValue ?? 0) },
            memoryFootprintBytes: (memory?["memory_footprint"] as? NSNumber)?.intValue
        )
    }

    private static func threads(_ raw: [[String: Any]], images source: [[String: Any]], into images: inout [Image]) -> [Thread] {
        let ordered = raw.sorted { ($0["crashed"] as? Bool ?? false) && !($1["crashed"] as? Bool ?? false) }
        let byBase = Dictionary(source.compactMap { image in
            (image["image_addr"] as? NSNumber).map { ($0.uint64Value, image) }
        }, uniquingKeysWith: { first, _ in first })
        var indexes: [UInt64: Int] = [:]
        return ordered.prefix(maxThreads).map { thread in
            let crashed = thread["crashed"] as? Bool ?? false
            let contents = (thread["backtrace"] as? [String: Any])?["contents"] as? [[String: Any]] ?? []
            let limit = crashed ? crashedFrameLimit : otherFrameLimit
            let frames = contents.prefix(limit).map { frame -> Frame in
                let address = (frame["instruction_addr"] as? NSNumber)?.uint64Value ?? 0
                var imageIndex: Int?
                var offset: String?
                if let base = (frame["object_addr"] as? NSNumber)?.uint64Value, let image = byBase[base] {
                    imageIndex = indexes[base] ?? {
                        images.append(Image(
                            name: imageName(image["name"] as? String ?? frame["object_name"] as? String ?? ""),
                            uuid: (image["uuid"] as? String).map { sanitized($0, limit: nameLimit) },
                            base: hex(base)
                        ))
                        indexes[base] = images.count - 1
                        return images.count - 1
                    }()
                    offset = address >= base ? hex(address - base) : nil
                }
                return Frame(address: hex(address), image: imageIndex, offset: offset, symbol: (frame["symbol_name"] as? String).map { sanitizedSymbol($0) })
            }
            return Thread(
                index: (thread["index"] as? NSNumber)?.intValue ?? 0, crashed: crashed,
                name: (thread["name"] as? String).map { sanitized($0, limit: nameLimit) }, frames: Array(frames),
                framesOmitted: contents.count > limit ? contents.count - limit : nil
            )
        }
    }

    private static func imageName(_ path: String) -> String {
        sanitized((path as NSString).lastPathComponent, limit: nameLimit)
    }

    private static func sanitizedSymbol(_ raw: String) -> String {
        String(raw.unicodeScalars.prefix(symbolLimit).map { $0.isASCII && $0.value >= 0x20 ? Character($0) : "_" })
    }

    private static func hex(_ value: UInt64) -> String {
        "0x" + String(value, radix: 16)
    }
}
