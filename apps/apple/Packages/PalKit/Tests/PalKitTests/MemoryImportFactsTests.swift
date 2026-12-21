import Testing

@testable import PalSettings

@Suite("Memory import fact count")
struct MemoryImportFactsTests {
    @Test func emptyTextHasNoFacts() {
        #expect(MemoryImportFacts.count(in: "") == 0)
    }

    @Test func onlyLineBreaksHaveNoFacts() {
        #expect(MemoryImportFacts.count(in: "\n\n\r\n") == 0)
    }

    @Test func whitespaceOnlyLinesAreNotFacts() {
        #expect(MemoryImportFacts.count(in: "   \n\t\n\u{00A0}\u{00A0}\n") == 0)
    }

    @Test func oneLineIsOneFactWithOrWithoutTrailingBreak() {
        #expect(MemoryImportFacts.count(in: "I prefer short answers.") == 1)
        #expect(MemoryImportFacts.count(in: "I prefer short answers.\n") == 1)
    }

    @Test func blankAndWhitespaceLinesBetweenFactsAreSkipped() {
        let text = "I live in Ho Chi Minh City.\n\n  \nI build iOS and Mac apps.\r\n\tMy cat is called Mochi.  \n"
        #expect(MemoryImportFacts.count(in: text) == 3)
    }

    @Test func manyFactsAreAllCounted() {
        let text = (1...250).map { "fact \($0)" }.joined(separator: "\n")
        #expect(MemoryImportFacts.count(in: text) == 250)
    }
}
