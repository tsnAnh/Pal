@testable import PalChat
import Testing

@Suite("File mentions")
struct FileMentionTests {
    private func paths(_ text: String) -> [String] { FileMentions.find(in: text).map(\.path) }

    @Test("a path with dots and dashes is kept whole")
    func dotsAndDashes() {
        #expect(paths("here @file:.hermes/profiles/reels-affiliate/attachments/cookies.txt") == [".hermes/profiles/reels-affiliate/attachments/cookies.txt"])
    }

    @Test("trailing punctuation is not part of the path", arguments: [
        ("see @file:a/report.csv, then", "a/report.csv"),
        ("(@file:a/report.csv)", "a/report.csv"),
        ("\"@file:a/report.csv\"", "a/report.csv"),
        ("is it @file:a/report.csv?", "a/report.csv"),
        ("done @file:a/report.csv.", "a/report.csv"),
        ("@file:a/b(1).txt", "a/b(1).txt"),
    ])
    func trailingPunctuation(text: String, expected: String) {
        #expect(paths(text) == [expected])
    }

    @Test("a backtick-quoted path may contain spaces")
    func quotedPath() {
        let mention = FileMentions.find(in: "x @file:`docs/My Notes.md` y").first
        #expect(mention?.path == "docs/My Notes.md")
        #expect(mention?.name == "My Notes.md")
    }

    @Test("the label is the file name only")
    func labelIsFileName() {
        let mention = FileMentions.find(in: "@file:/srv/docs/arena/run-a.md").first
        #expect(mention?.name == "run-a.md")
    }

    @Test("several mentions on one line, in order")
    func several() {
        #expect(paths("@file:a.png and @folder:src/Views/ and @file:b.swift") == ["a.png", "src/Views", "b.swift"])
    }

    @Test("the range covers the whole raw reference and nothing after it")
    func rangeCoversReference() {
        let text = "ask @file:a/b.txt, ok"
        let mention = FileMentions.find(in: text).first
        #expect(mention.map { String(text[$0.range]) } == "@file:a/b.txt")
    }

    @Test("text that only looks like a reference is left alone", arguments: [
        "mail me@file:x.txt", "@file:", "@file: spaced.txt", "plain @diff", "@files:a.txt",
    ])
    func notAReference(text: String) {
        #expect(FileMentions.find(in: text).isEmpty)
    }

    @Test("kind follows the extension, folders and unknown extensions fall back")
    func kinds() {
        func kind(_ text: String) -> FileMentionKind? { FileMentions.find(in: text).first?.kind }
        #expect(kind("@file:cover.PNG") == .image)
        #expect(kind("@file:a/main.swift") == .code)
        #expect(kind("@file:cookies.txt") == .document)
        #expect(kind("@file:report.csv") == .document)
        #expect(kind("@file:archive.weird") == .document)
        #expect(kind("@file:Makefile") == .document)
        #expect(kind("@folder:src/Views/") == .folder)
        #expect(kind("@file:src/") == .folder)
    }
}
