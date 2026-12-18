import Foundation
import PalRoster
import Testing

@Suite("Roster order")
struct RosterOrderTests {
    private typealias Entry = RosterOrder.Entry

    private static func entry(_ name: String, _ seconds: Double?) -> Entry {
        Entry(name: name, displayName: name.capitalized, lastActive: seconds.map { Date(timeIntervalSince1970: $0) })
    }

    @Test func theNewestActivityLeadsAndUnknownActivityTrails() {
        var order = RosterOrder()
        let names = order.arrange([Self.entry("zeta", nil), Self.entry("old", 100), Self.entry("alpha", nil), Self.entry("new", 300)])
        #expect(names == ["new", "old", "alpha", "zeta"])
    }

    @Test func aBotWithANewMessageMovesToTheTop() {
        var order = RosterOrder()
        _ = order.arrange([Self.entry("a", 300), Self.entry("b", 200), Self.entry("c", 100)])
        #expect(order.arrange([Self.entry("a", 300), Self.entry("b", 200), Self.entry("c", 400)]) == ["c", "a", "b"])
    }

    @Test func equalTimesKeepOneOrderWhateverTheInputOrder() {
        var order = RosterOrder()
        let forward = order.arrange([Self.entry("b", 100), Self.entry("a", 100), Self.entry("c", 100)])
        var other = RosterOrder()
        let backward = other.arrange([Self.entry("c", 100), Self.entry("a", 100), Self.entry("b", 100)])
        #expect(forward == ["a", "b", "c"])
        #expect(backward == forward)
    }

    @Test func aBotWhoseActivityBecomesUnknownKeepsItsPlace() {
        var order = RosterOrder()
        _ = order.arrange([Self.entry("a", 300), Self.entry("b", 200), Self.entry("c", 100)])
        #expect(order.arrange([Self.entry("a", 300), Self.entry("b", nil), Self.entry("c", 100)]) == ["a", "b", "c"])
    }

    @Test func aHeldRosterKeepsItsOrderUntilReleased() {
        var order = RosterOrder()
        _ = order.arrange([Self.entry("a", 300), Self.entry("b", 200), Self.entry("c", 100)])
        _ = order.hold(true)
        let updated = [Self.entry("a", 300), Self.entry("b", 200), Self.entry("c", 400), Self.entry("d", 500)]
        #expect(order.arrange(updated) == ["a", "b", "c", "d"])
        _ = order.hold(false)
        #expect(order.arrange(updated) == ["d", "c", "a", "b"])
    }

    @Test func aHeldRosterDropsBotsThatLeft() {
        var order = RosterOrder()
        _ = order.arrange([Self.entry("a", 300), Self.entry("b", 200)])
        _ = order.hold(true)
        #expect(order.arrange([Self.entry("b", 200)]) == ["b"])
    }
}
