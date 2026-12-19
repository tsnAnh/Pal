import PalRoster
import Testing

@Suite("Bot name state")
struct BotNameStateTests {
    private func rename(_ entered: String, current: String = "Scout", taken: Set<String> = []) -> BotNameState {
        BotNameState(renaming: entered, current: current, takenSlugs: taken)
    }

    @Test func creatingClassifiesTheNameWithoutAGatewayRoundTrip() {
        #expect(BotNameState(creating: "", takenSlugs: []) == .empty)
        #expect(BotNameState(creating: "root", takenSlugs: []) == .invalid)
        #expect(BotNameState(creating: "Designer", takenSlugs: ["designer"]) == .taken)
        #expect(BotNameState(creating: "Atlas", takenSlugs: ["designer"]) == .valid)
    }

    @Test func aReservedNameStaysInvalidEvenWhenTheGatewayCalledItTaken() {
        #expect(BotNameState(creating: "root", takenSlugs: [], refusal: .taken) == .invalid)
    }

    @Test func renamingTheSameTitleOrNothingCannotBeSaved() {
        #expect(rename("") == .empty)
        #expect(rename("  Scout ") == .unchanged)
        #expect(!rename("Scout").allowsSubmit)
        #expect(!rename("").allowsSubmit)
    }

    @Test func aTitleOverTheLimitIsRefused() {
        #expect(rename(String(repeating: "a", count: 61)) == .tooLong)
        #expect(rename(String(repeating: "a", count: 60)) == .valid)
        #expect(rename(String(repeating: "a", count: 61)).isRefusal)
    }

    @Test func aRenameHoldsTheTitleToTheSameNameRulesAsACreate() {
        #expect(rename("root") == .invalid)
        #expect(rename("!!!") == .invalid)
        #expect(rename("Atlas", taken: ["atlas"]) == .taken)
        #expect(rename("Atlas", taken: ["scout"]) == .valid)
    }
}
