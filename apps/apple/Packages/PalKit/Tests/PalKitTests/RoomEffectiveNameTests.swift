import PalBotProfile
import Testing

@Suite("Room effective name")
struct RoomEffectiveNameTests {
    private func seats(_ names: [String?]) -> [RoomRoster.Seat] {
        names.enumerated().map { RoomRoster.Seat(profile: "p\($0.offset)", displayName: $0.element) }
    }

    @Test("a typed name wins over the members and is trimmed")
    func typedNameWins() {
        #expect(RoomRoster.effectiveName(typed: "  Launch  ", seats: seats(["Pal", "Flow"])) == "Launch")
    }

    @Test("an empty or blank name falls back to the members in pick order")
    func blankNameUsesMembers() {
        #expect(RoomRoster.effectiveName(typed: "", seats: seats(["Pal", "Flow Canary", "Reels"])) == "Pal, Flow Canary, Reels")
        #expect(RoomRoster.effectiveName(typed: " \n ", seats: seats(["Pal", "Flow"])) == "Pal, Flow")
    }

    @Test("a member without a display name shows its profile")
    func missingDisplayNameShowsProfile() {
        #expect(RoomRoster.effectiveName(typed: "", seats: seats(["Pal", nil, "  "])) == "Pal, p1, p2")
    }

    @Test("a long member list is cut to the name limit without trailing blanks")
    func longListIsCut() {
        let long = seats((0..<6).map { _ in String(repeating: "x", count: 19) })
        let name = RoomRoster.effectiveName(typed: "", seats: long)
        #expect(name.count <= RoomsService.maxNameLength)
        #expect(name == name.trimmingCharacters(in: .whitespaces))
        #expect(name.hasPrefix(String(repeating: "x", count: 19) + ", "))
        let exact = seats([String(repeating: "y", count: 119), "z"])
        #expect(RoomRoster.effectiveName(typed: "", seats: exact) == String(repeating: "y", count: 119))
    }

    @Test("nothing typed and nobody picked gives no name")
    func nothingGivesEmpty() {
        #expect(RoomRoster.effectiveName(typed: "", seats: []) == "")
    }

    @Test("a typed name over the limit is returned whole so create refuses it")
    func overlongTypedNameIsNotCut() {
        let typed = String(repeating: "a", count: RoomsService.maxNameLength + 1)
        #expect(RoomRoster.effectiveName(typed: typed, seats: seats(["Pal", "Flow"])) == typed)
    }
}
