import Foundation
import PalBlackBox
import Testing

struct ReplayReportFixtureTests {
    private static let reports: URL = {
        var url = URL(fileURLWithPath: #filePath)
        for _ in 0..<7 { url.deleteLastPathComponent() }
        return url.appendingPathComponent("tests/replay/reports", isDirectory: true)
    }()

    private static let files: [URL] = {
        ((try? FileManager.default.contentsOfDirectory(at: reports, includingPropertiesForKeys: nil)) ?? [])
            .filter { $0.pathExtension == "json" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
    }()

    private static func snapshot(_ file: URL) throws -> BlackBoxSnapshot {
        let report = try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
        return try BlackBoxSnapshot.decode(JSONSerialization.data(withJSONObject: try #require(report["black_box"])))
    }

    @Test func theReportFixturesAreFound() {
        #expect(Self.files.count >= 6, "no report fixtures under \(Self.reports.path)")
    }

    @Test(arguments: ReplayReportFixtureTests.files)
    func theRulesGiveTheMarksTheFixtureStores(_ file: URL) throws {
        let snapshot = try Self.snapshot(file)
        #expect(snapshot.replayedMarks() == snapshot.marks, "\(file.lastPathComponent) stores marks the rules do not give")
    }

    @Test func aNormalChatWithAReconnectIsUnmarked() throws {
        let file = try #require(Self.files.first { $0.lastPathComponent == "normal-chat-with-reconnect.json" })
        #expect(try Self.snapshot(file).replayedMarks().isEmpty)
    }
}
