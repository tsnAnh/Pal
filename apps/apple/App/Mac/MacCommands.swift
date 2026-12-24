#if os(macOS)
import PalDesign
import PalSettings
import SwiftUI

struct MacCommands: Commands {
    let shell: MacShell
    let roster: RosterModel
    let router: AppRouter
    let rooms: RoomsModel
    let connection: ConnectionModel
    let shortcuts: ShortcutStore
    let reports: ReportCenter
    let updater: AppUpdater?

    var body: some Commands {
        CommandGroup(after: .appInfo) {
            if let updater {
                Button("Check for Updates…") { updater.checkForUpdates() }
                if updater.staged != nil {
                    Button("Restart to Update") { updater.restartToUpdate() }
                }
            }
        }
        CommandGroup(replacing: .newItem) {
            item(.newBot) { router.present(.createBot) }
            if rooms.canCreate {
                item(.newGroupChat) { rooms.showsCreate = true }
            }
        }
        CommandGroup(replacing: .appSettings) {
            item(.settings) { router.present(.settings) }
        }
        CommandGroup(after: .textEditing) {
            Divider()
            item(.findInChat) { shell.beginFind() }
            item(.search) { router.openSearch() }
            item(.searchAlternate) { router.openSearch() }
        }
        CommandGroup(replacing: .sidebar) {
            item(.toggleSidebar) { shell.toggleSidebar() }
            item(.details) { shell.toggleDetails() }
            item(.connectApps) { router.openApps() }
            if router.capabilities.contains(.kanban) {
                item(.kanban) { router.presentKanban() }
            }
        }
        CommandMenu("Bots") {
            item(.previousBot) { step(-1) }
            item(.nextBot) { step(1) }
            Divider()
            ForEach(1...9, id: \.self) { number in
                Button("Go to Bot \(number)") { openBot(at: number - 1) }
                    .keyboardShortcut(KeyEquivalent(Character(String(number))), modifiers: .command)
            }
            Divider()
            item(.focusComposer) { shell.focusComposer() }
        }
        CommandGroup(replacing: .help) {
            item(.shortcuts) { shell.showsShortcuts = true }
            if reports.isAvailable {
                Button(String(localized: ShortcutAction.reportProblem.localizedTitle)) { reports.beginReport() }
                    .keyboardShortcut(shortcuts.keyboardShortcut(for: .reportProblem))
            }
        }
    }

    private func item(_ shortcut: ShortcutAction, action: @escaping () -> Void) -> some View {
        Button(String(localized: shortcut.localizedTitle)) {
            guard connection.isConnected else { return }
            action()
        }
        .keyboardShortcut(shortcuts.keyboardShortcut(for: shortcut))
    }

    private func openBot(at index: Int) {
        guard connection.isConnected else { return }
        let bots = MacShell.ordered(roster)
        guard bots.indices.contains(index) else { return }
        router.openChat(botName: bots[index].name)
    }

    private func step(_ offset: Int) {
        let bots = MacShell.ordered(roster)
        guard !bots.isEmpty else { return }
        let current = router.currentBotName.flatMap { name in bots.firstIndex { $0.name == name } }
        let next = current.map { ($0 + offset + bots.count) % bots.count } ?? (offset > 0 ? 0 : bots.count - 1)
        router.openChat(botName: bots[next].name)
    }
}

private struct MacShortcutRow: Identifiable {
    let id: String
    let title: LocalizedStringKey
    var caption: LocalizedStringKey?
    let chords: [[String]]
    var joiner: LocalizedStringKey = "or"
}

private struct MacShortcutSection: Identifiable {
    let title: LocalizedStringKey
    let rows: [MacShortcutRow]

    var id: String { "\(title)" }
}

struct MacShortcutsSheet: View {
    @Environment(ShortcutStore.self) private var store

    private func row(_ action: ShortcutAction, _ title: LocalizedStringKey) -> MacShortcutRow {
        MacShortcutRow(id: action.rawValue, title: title, chords: store.chord(for: action).map { [$0.glyphs] } ?? [])
    }

    private func chords(_ actions: ShortcutAction...) -> [[String]] {
        actions.compactMap { store.chord(for: $0)?.glyphs }
    }

    private var left: [MacShortcutSection] {
        [
            MacShortcutSection(title: "Essentials", rows: [
                MacShortcutRow(id: "search", title: "Search", chords: chords(.search, .searchAlternate)),
                row(.newBot, "New Bot"),
                row(.newGroupChat, "New Group Chat"),
                MacShortcutRow(id: "send", title: "Send", caption: "⇧↩ for new line", chords: [["↩"]]),
                MacShortcutRow(id: "goToBot", title: "Go to Bot", chords: [["⌘", "1–9"]]),
                row(.toggleSidebar, "Show or hide sidebar"),
                row(.settings, "Settings"),
                row(.shortcuts, "Keyboard shortcuts")
            ]),
            MacShortcutSection(title: "Navigation", rows: [
                MacShortcutRow(id: "stepBot", title: "Previous / next Bot", chords: chords(.previousBot, .nextBot), joiner: "/")
            ])
        ]
    }

    private var right: [MacShortcutSection] {
        [
            MacShortcutSection(title: "Chat", rows: [
                row(.focusComposer, "Focus chat"),
                row(.findInChat, "Find in chat")
            ]),
            MacShortcutSection(title: "Panels", rows: [
                row(.details, "Details"),
                row(.connectApps, "Apps"),
                row(.kanban, "Pal Kanban")
            ]),
            MacShortcutSection(title: "Window", rows: [
                MacShortcutRow(id: "fullScreen", title: "Full screen", chords: [["⌃", "⌘", "F"]])
            ])
        ]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Keyboard shortcuts")
                .font(.body.weight(.medium))
                .foregroundStyle(PalTokens.textPrimary)
                .accessibilityAddTraits(.isHeader)
                .padding(.leading, PalMetrics.macPanelTitleClearance)
                .padding(.top, 19.5)
                .padding(.bottom, 17)
            HStack(alignment: .top, spacing: 58) {
                column(left)
                column(right)
            }
        }
        .padding(.horizontal, 29)
        .padding(.bottom, 24)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("shortcutsContent")
    }

    private func column(_ sections: [MacShortcutSection]) -> some View {
        VStack(alignment: .leading, spacing: 19) {
            ForEach(sections) { section in
                VStack(alignment: .leading, spacing: 3) {
                    Text(section.title)
                        .font(.body)
                        .foregroundStyle(PalTokens.textPrimary)
                        .frame(height: 16)
                    VStack(spacing: 0) {
                        ForEach(Array(section.rows.enumerated()), id: \.element.id) { index, row in
                            rowView(row)
                                .overlay(alignment: .bottom) {
                                    if index < section.rows.count - 1 { PalHairline(color: PalTokens.hairline) }
                                }
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private func rowView(_ row: MacShortcutRow) -> some View {
        HStack(spacing: 8) {
            Text(row.title)
                .font(.body)
                .foregroundStyle(PalTokens.textPrimary)
            if let caption = row.caption {
                Text(caption)
                    .font(.subheadline)
                    .foregroundStyle(PalTokens.textTertiary)
            }
            Spacer(minLength: 8)
            HStack(spacing: 5) {
                ForEach(Array(row.chords.enumerated()), id: \.offset) { index, chord in
                    if index > 0 {
                        Text(row.joiner).font(.caption).foregroundStyle(PalTokens.textTertiary)
                    }
                    HStack(spacing: 2) {
                        ForEach(Array(chord.enumerated()), id: \.offset) { _, glyph in MacKeycap(glyph: glyph) }
                    }
                }
            }
        }
        .frame(height: 31.5)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("shortcut-\(row.id)")
    }
}
#endif
