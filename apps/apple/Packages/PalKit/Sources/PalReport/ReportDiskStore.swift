import Foundation

struct ReportDiskStore: Sendable {
    struct Payload: Codable {
        var blackBoxBody: String
        var chat: String?
    }

    let directory: URL

    private static let metaName = "report.json"
    private static let payloadName = "payload.json"
    private static let screenshotName = "screenshot.bin"

    private var writeOptions: Data.WritingOptions {
        #if os(iOS)
        [.atomic, .completeFileProtectionUntilFirstUserAuthentication]
        #else
        [.atomic]
        #endif
    }

    static func isValidKey(_ key: String) -> Bool {
        (16...64).contains(key.utf8.count) && key.unicodeScalars.allSatisfy { scalar in
            scalar.isASCII && (scalar.properties.isAlphabetic || ("0"..."9").contains(scalar) || scalar == "-")
        }
    }

    func loadAll() -> [StoredReport] {
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: directory.path) else { return [] }
        return names.compactMap { name in
            guard let report = read(name) else {
                remove(name)
                return nil
            }
            return report
        }
    }

    func save(_ report: OutgoingReport) throws {
        try prepare(report.key)
        let payload = Payload(blackBoxBody: report.blackBoxBody, chat: report.chat)
        try Self.encoder.encode(payload).write(to: file(report.key, Self.payloadName), options: writeOptions)
        if let screenshot = report.screenshot {
            try screenshot.write(to: file(report.key, Self.screenshotName), options: writeOptions)
        }
        try update(StoredReport(report))
    }

    func update(_ report: StoredReport) throws {
        try prepare(report.key)
        var persisted = report
        if persisted.delivery == .sending { persisted.delivery = .waiting }
        try Self.encoder.encode(persisted).write(to: file(report.key, Self.metaName), options: writeOptions)
    }

    func payload(of report: StoredReport) -> OutgoingReport? {
        guard let payload = try? Self.decoder.decode(Payload.self, from: Data(contentsOf: file(report.key, Self.payloadName))) else { return nil }
        let screenshot = report.hasScreenshot ? try? Data(contentsOf: file(report.key, Self.screenshotName)) : nil
        if report.hasScreenshot, screenshot == nil { return nil }
        return OutgoingReport(
            key: report.key, createdAt: report.createdAt, accountID: report.accountID, sentence: report.sentence, device: report.device,
            appVersion: report.appVersion, build: report.build, blackBoxBody: payload.blackBoxBody, chat: payload.chat,
            screenshot: screenshot, problem: report.problem
        )
    }

    func dropPayload(_ key: String) {
        try? FileManager.default.removeItem(at: file(key, Self.payloadName))
        try? FileManager.default.removeItem(at: file(key, Self.screenshotName))
    }

    func remove(_ key: String) {
        guard Self.isValidKey(key) else { return }
        try? FileManager.default.removeItem(at: folder(key))
    }

    private func read(_ name: String) -> StoredReport? {
        guard Self.isValidKey(name), let report = try? Self.decoder.decode(StoredReport.self, from: Data(contentsOf: file(name, Self.metaName))),
              report.key == name
        else { return nil }
        guard report.delivery.isSent || payload(of: report) != nil else { return nil }
        if report.delivery.isSent { dropPayload(name) }
        return report
    }

    private func folder(_ key: String) -> URL { directory.appendingPathComponent(key, isDirectory: true) }

    private func file(_ key: String, _ name: String) -> URL { folder(key).appendingPathComponent(name) }

    private func prepare(_ key: String) throws {
        var root = directory
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        try Self.excludeFromBackup(&root)
        var folder = folder(key)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try Self.excludeFromBackup(&folder)
    }

    private static func excludeFromBackup(_ url: inout URL) throws {
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try url.setResourceValues(values)
    }

    private static var encoder: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .secondsSince1970
        return encoder
    }

    private static var decoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .secondsSince1970
        return decoder
    }
}
