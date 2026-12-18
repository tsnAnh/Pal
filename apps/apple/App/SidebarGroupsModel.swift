import Foundation
import Observation
import PalDiagnostics
import PalRoster

enum SidebarGroupsEdit: Sendable {
    case assign(bot: String, group: String?)
    case create(name: String, bot: String, id: String)
    case place(bot: String, group: String, before: String?, displayed: [String])
    case rename(group: String, name: String)
    case delete(group: String)
    case toggle(group: String?)

    func apply(to groups: inout SidebarGroups, now: Date) {
        switch self {
        case .assign(let bot, let group): groups.assign(bot, to: group)
        case .create(let name, let bot, let id): groups.createGroup(named: name, with: bot, makeID: { id })
        case .place(let bot, let group, let anchor, let displayed):
            groups.place(bot, in: group, before: anchor, displayed: displayed, now: now)
        case .rename(let group, let name): groups.rename(group, to: name)
        case .delete(let group): groups.delete(group)
        case .toggle(let group): groups.toggleCollapsed(group)
        }
    }
}

enum SidebarGroupPrompt: Equatable, Identifiable {
    case newGroup(bot: String)
    case rename(group: String, current: String)

    var id: String {
        switch self {
        case .newGroup(let bot): "new-\(bot)"
        case .rename(let group, _): "rename-\(group)"
        }
    }
}

@MainActor
@Observable
final class SidebarGroupsModel {
    nonisolated static let ungroupedTitle = "Chưa xếp"

    private(set) var sections: [SidebarSection] = []
    private(set) var groups = SidebarGroups()
    private(set) var isReadable = true
    var prompt: SidebarGroupPrompt?
    var movingBot: String?
    var report: ((any Error) -> Void)?

    @ObservationIgnored private let gateway: RosterGateway
    @ObservationIgnored private let now: () -> Date
    @ObservationIgnored private let makeID: () -> String
    @ObservationIgnored private var layout = SidebarLayout()
    @ObservationIgnored private var home: String?
    @ObservationIgnored private var server = SidebarGroups()
    @ObservationIgnored private var inflight = 0
    @ObservationIgnored private var tail: Task<Void, Never>?
    @ObservationIgnored private var bots: [BotRow] = []

    init(gateway: RosterGateway, now: @escaping () -> Date = Date.init, makeID: @escaping () -> String = { UUID().uuidString }) {
        self.gateway = gateway
        self.now = now
        self.makeID = makeID
    }

    var showsGroups: Bool { isReadable && sections.contains { $0.groupID != nil } }

    var canEdit: Bool { isReadable && home != nil }

    func reset() {
        tail?.cancel()
        tail = nil
        inflight = 0
        home = nil
        server = SidebarGroups()
        groups = SidebarGroups()
        isReadable = true
        sections = []
        bots = []
        layout = SidebarLayout()
        prompt = nil
        movingBot = nil
    }

    func ingest(_ profiles: [RosterProfile]) {
        guard let source = profiles.first(where: \.isDefault) ?? profiles.first(where: \.isPrimary) else {
            home = nil
            return
        }
        home = source.name
        switch SidebarGroups.stored(in: source.botMeta.fields) {
        case .absent: adopt(SidebarGroups(), readable: true)
        case .groups(let stored): adopt(stored, readable: true)
        case .unreadable: adopt(server, readable: false)
        }
    }

    func arrange(_ rows: [BotRow]) {
        bots = rows
        rebuild(releasingHold: false)
    }

    func hold(_ held: Bool) {
        if layout.hold(held) { rebuild(releasingHold: false) }
    }

    func section(of bot: String) -> SidebarSection? {
        sections.first { $0.bots.contains(bot) }
    }

    func isMember(_ bot: String, of group: String) -> Bool { groups.groupID(of: bot) == group }

    func assign(_ bot: String, to group: String?) { commit(.assign(bot: bot, group: group)) }

    func toggle(_ section: SidebarSection) { commit(.toggle(group: section.groupID)) }

    func submit(_ prompt: SidebarGroupPrompt, name: String) {
        guard let valid = SidebarGroups.validName(name) else { return }
        switch prompt {
        case .newGroup(let bot): commit(.create(name: valid, bot: bot, id: makeID()))
        case .rename(let group, _): commit(.rename(group: group, name: valid))
        }
    }

    func delete(_ group: String) { commit(.delete(group: group)) }

    func drop(_ bot: String, into section: SidebarSection, before anchor: String?) {
        guard canEdit, bots.contains(where: { $0.name == bot }) else { return }
        if let group = section.groupID {
            commit(.place(bot: bot, group: group, before: anchor, displayed: section.bots))
        } else {
            commit(.assign(bot: bot, group: nil))
        }
    }

    func settled() async {
        await tail?.value
    }

    private func adopt(_ stored: SidebarGroups, readable: Bool) {
        server = stored
        isReadable = readable
        if inflight == 0 { groups = stored }
        rebuild(releasingHold: false)
    }

    private func commit(_ edit: SidebarGroupsEdit) {
        guard canEdit, let home else { return }
        let stamp = now()
        var next = groups
        edit.apply(to: &next, now: stamp)
        groups = next
        inflight += 1
        rebuild(releasingHold: true)
        let gateway = gateway
        let previous = tail
        tail = Task { [weak self] in
            await previous?.value
            do {
                let meta = try await BotMetaWriter(gateway: gateway).update(home) { fields in
                    let stored = SidebarGroups.stored(in: fields)
                    guard stored != .unreadable else { return fields }
                    var document = stored.groupsOrEmpty
                    edit.apply(to: &document, now: stamp)
                    return document.writing(into: fields)
                }
                self?.server = SidebarGroups.stored(in: meta.fields).groupsOrEmpty
            } catch is CancellationError {
                return
            } catch {
                self?.report?(error)
            }
            self?.settle()
        }
    }

    private func settle() {
        inflight = max(0, inflight - 1)
        guard inflight == 0 else { return }
        groups = server
        rebuild(releasingHold: true)
    }

    private func rebuild(releasingHold: Bool) {
        let rows = bots.filter { !$0.isHidden && !$0.isPinned }.map {
            SidebarRow(name: $0.name, lastActive: $0.lastActive, isUnread: $0.isUnread)
        }
        let next = layout.sections(groups: groups, rows: rows, releasingHold: releasingHold)
        if next != sections { sections = next }
    }
}
