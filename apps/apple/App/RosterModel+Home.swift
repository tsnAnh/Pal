import PalRoster

enum HomeContent: Equatable {
    case loading
    case unreachable
    case empty(hero: [BotRow])
    case roster(hero: [BotRow], offline: Bool)
}

struct HomeRosterFacts {
    let pinned: [BotRow]
    let listed: [BotRow]
    let hasHidden: Bool
    let hasRooms: Bool
    let isLoaded: Bool
    let link: GatewayLink

    var content: HomeContent {
        guard !pinned.isEmpty || !listed.isEmpty || hasHidden else {
            if isLoaded { return .empty(hero: []) }
            return link == .offline ? .unreachable : .loading
        }
        if isLoaded, !hasHidden, !hasRooms, listed.allSatisfy(\.isPrimary) {
            return .empty(hero: pinned + listed)
        }
        return .roster(hero: pinned, offline: link == .offline)
    }
}

extension RosterModel {
    func homeContent(roomCount: Int) -> HomeContent {
        HomeRosterFacts(
            pinned: pinned,
            listed: rows,
            hasHidden: !hiddenBots.isEmpty,
            hasRooms: roomCount > 0,
            isLoaded: isLoaded,
            link: link
        ).content
    }

    var homeRunLeads: Set<String> {
        if groupsModel.showsGroups {
            return Set(groupsModel.sections.compactMap(\.bots.first))
        }
        return Set(rows.prefix(1).map(\.name))
    }
}
