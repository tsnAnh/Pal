import PalRoster
import Testing

@Suite("Create bot gate")
struct CreateBotGateTests {
    private func gate(
        _ name: String, taken: Set<String> = [], refusal: BotNameState.Refusal? = nil, creating: Bool = false
    ) -> CreateBotGate {
        CreateBotGate(name: BotNameState(creating: name, takenSlugs: taken, refusal: refusal), isCreating: creating)
    }

    @Test func anEmptyNameNeedsAName() {
        #expect(gate("") == .needsName)
        #expect(gate("   ") == .needsName)
        #expect(!gate("").canCreate)
    }

    @Test func aNameTheAppCannotUseAsksForAnotherOne() {
        #expect(gate("default") == .pickAnotherName)
        #expect(gate("!!!") == .pickAnotherName)
        #expect(!gate("default").canCreate)
    }

    @Test func aNameAnotherBotHoldsAsksForAnotherOneAsSoonAsItMatches() {
        #expect(gate("Designer", taken: ["designer"]) == .pickAnotherName)
        #expect(gate("  designer ", taken: ["designer"]) == .pickAnotherName)
        #expect(gate("Designer 2", taken: ["designer"]) == .ready)
    }

    @Test func aNameTheGatewayRefusedAsksForAnotherOne() {
        #expect(gate("Scout", refusal: .taken) == .pickAnotherName)
        #expect(gate("Scout", refusal: .invalid) == .pickAnotherName)
        #expect(!gate("Scout", refusal: .taken).canCreate)
    }

    @Test func aValidNameIsReady() {
        #expect(gate("Scout") == .ready)
        #expect(gate("Scout").canCreate)
    }

    @Test func creatingBeatsEveryOtherState() {
        #expect(gate("Scout", creating: true) == .creating)
        #expect(gate("", creating: true) == .creating)
        #expect(!gate("Scout", creating: true).canCreate)
    }
}
