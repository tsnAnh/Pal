import Foundation
import PalConnect
import PalDevice
import PalDiagnostics
import PalProtocol

struct ConnectRowCache {
    struct Key: Equatable {
        let revision: Int
        let busy: Set<String>
        let failures: [String: String]
        let t3Reach: T3Reach?
        let bot: ConnectBotInstall
    }

    let key: Key
    let entries: [ConnectDeskEntry]
}

struct ConnectWorkbenchKey: Equatable {
    let rows: ConnectRowCache.Key
    let query: String
    let chip: ConnectChip
    let deviceRows: Int
}

struct ConnectSectionEntries: Identifiable {
    let section: ConnectSection
    let entries: [ConnectDeskEntry]

    var id: String { section.id }
}

struct ConnectInstalledItem: Identifiable {
    let id: String
    let name: String
    let entry: ConnectDeskEntry

    var app: ConnectApp { entry.app }

    var needsSignIn: Bool { entry.row.needsSignIn }

    var subtitle: String {
        if needsSignIn { return entry.row.summary }
        return app.opensDetails ? app.accountLine ?? "" : ConnectCountLine.text(connectors: 1)
    }
}

struct ConnectWorkbench {
    let chips: ConnectChipBar
    let chip: ConnectChip
    let desk: [ConnectDeskEntry]
    let sections: [ConnectSectionEntries]
    let addable: [ConnectDeskEntry]
    let skills: [InstalledSkill]
    let privateSkills: [InstalledSkill]

    var installed: [ConnectInstalledItem] {
        desk.map { ConnectInstalledItem(id: $0.app.id, name: $0.row.name, entry: $0) }
    }

    var needsSignIn: Int { ConnectDeskSummary(entries: desk).needsSignIn }
}

struct ConnectWorkbenchCache {
    let key: ConnectWorkbenchKey
    let workbench: ConnectWorkbench
}

extension ConnectAppsModel {
    var workbench: ConnectWorkbench {
        let entries = cachedEntries()
        let device = devices.thisDevice
        let bar = ConnectChipBar(rows: entries.map(\.row), categories: catalog.categories)
        let active = bar.offers(chip) ? chip : ConnectChip.all
        let key = ConnectWorkbenchKey(rows: rowCacheKey, query: trimmedQuery, chip: active, deviceRows: device.rows.count)
        if let held = workbenchCache, held.key == key { return held.workbench }
        let perf = PalPerf.begin("connect.sections.main"); defer { perf.end() }
        sectionBuilds += 1
        let needle = key.query
        let matched = needle.isEmpty ? entries : entries.filter { ConnectCatalog.matches($0.app, needle: needle) }
        let byID = Dictionary(matched.map { ($0.row.id, $0) }, uniquingKeysWith: { first, _ in first })
        let sections = ConnectAppsLayout.sections(
            rows: matched.map(\.row), categories: catalog.categories, chip: active, isSearching: !needle.isEmpty,
            device: (title: device.title, count: device.rows.count)
        )
        .map { section in ConnectSectionEntries(section: section, entries: section.rows.compactMap { byID[$0.id] }) }
        let workbench = ConnectWorkbench(
            chips: bar, chip: active, desk: ConnectDesk.onDesk(entries), sections: sections,
            addable: matched.filter { $0.app.isOnePassword && $0.row.state == .connect } + matched.filter { $0.row.state == .notAllowed },
            skills: catalog.matchingSkills(needle), privateSkills: catalog.privateSkills
        )
        workbenchCache = ConnectWorkbenchCache(key: key, workbench: workbench)
        return workbench
    }

    func isExpanded(_ section: ConnectSection) -> Bool { expandedSections.contains(section.id) }

    func toggleExpanded(_ section: ConnectSection) {
        if !expandedSections.insert(section.id).inserted { expandedSections.remove(section.id) }
    }

    func selectChip(_ next: ConnectChip) {
        query = ""
        chip = next
    }

    func showSection(_ section: ConnectSection) {
        if let next = section.kind.chip { selectChip(next) }
    }

    func showInstalled() {
        navigation.showInstalled()
    }

    func leaveInstalled() {
        navigation.back()
        showsAllInstalled = false
    }
}
