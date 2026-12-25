#if os(macOS)
import PalDesign
import PalRoster
import SwiftUI

struct MacPalette: View {
    @LazyState private var model: SearchModel
    @State private var files: SearchFileOpener
    @State private var selection = 0
    @FocusState private var focused: Bool

    let roster: RosterModel
    let router: AppRouter
    let hub: SettingsHub
    let rooms: RoomsModel

    init(roster: RosterModel, router: AppRouter, hub: SettingsHub, rooms: RoomsModel, services: BotsServices) {
        self.hub = hub
        self.rooms = rooms
        _model = LazyState { SearchModel(roster: roster) }
        _files = State(initialValue: SearchFileOpener(services: services))
        self.roster = roster
        self.router = router
    }

    private var items: [SearchItem] {
        guard model.isIdleQuery else { return model.items }
        return (MacShell.ordered(roster) + roster.hiddenBots).map { .bot(BotHit(botName: $0.name, displayName: $0.displayName)) }
    }

    private var sections: [SearchSection<SettingsDestination>] {
        let settings = SettingsDestination.searchResults(for: model.query, availability: hub.availability)
        return SearchResults.sections(items: items, settings: settings, scope: model.scope, query: model.query)
    }

    private var flatRows: [SearchResultRow] { sections.flatMap(\.rows) }

    var body: some View {
        let sections = sections
        let rows = sections.flatMap(\.rows)
        VStack(spacing: 0) {
            searchField
            MacScopeChips(scopes: SearchScope.allCases, selection: Bindable(model).scope)
            if rows.isEmpty, !model.isIdleQuery, !model.isLoading {
                Text("No results for “\(model.query)”")
                    .font(.body)
                    .foregroundStyle(PalTokens.textSecondary)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 30)
                    .accessibilityIdentifier("searchNoResults")
            } else {
                results(sections, rows: rows)
            }
        }
        .preference(key: MacPanelCloseKey.self, value: MacPanelCloseOverride(hidden: true))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("searchScreen")
        .task { model.start() }
        .onDisappear { model.stop() }
        .searchFilePresentation(files)
        .onChange(of: model.query) { selection = 0 }
        .onChange(of: model.scope) { selection = 0 }
        .onChange(of: rows.count) { selection = min(selection, max(0, rows.count - 1)) }
    }

    private var searchField: some View {
        HStack(spacing: 12) {
            PalIcon("magnifyingglass", ink: .secondary)
                .font(.title3)
            PalTextField("", text: Bindable(model).query, prompt: Text("Search Bots, Chats, Settings…"))
                .font(.body)
                .foregroundStyle(PalTokens.textPrimary)
                .focused($focused)
                .onSubmit(openSelected)
                .onKeyPress(.downArrow) { move(1) }
                .onKeyPress(.upArrow) { move(-1) }
                .accessibilityLabel(Text("Search"))
                .accessibilityIdentifier("searchField")
        }
        .padding(.horizontal, 21)
        .frame(height: 60)
        .task {
            for _ in 0..<10 where !focused {
                focused = true
                try? await Task.sleep(for: .milliseconds(120))
            }
        }
    }

    private func results(_ sections: [SearchSection<SettingsDestination>], rows: [SearchResultRow]) -> some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    ForEach(sections) { section in
                        Text(section.id.title)
                            .font(.subheadline)
                            .foregroundStyle(PalTokens.textTertiary)
                            .padding(.horizontal, 11)
                            .padding(.top, 9)
                            .padding(.bottom, 6)
                        ForEach(section.rows) { row in
                            rowView(row, selected: rows.indices.contains(selection) && rows[selection].id == row.id)
                        }
                    }
                    if model.hasFailures {
                        Text("Some results couldn't load.")
                            .font(.subheadline)
                            .foregroundStyle(PalTokens.textSecondary)
                            .padding(12)
                            .accessibilityIdentifier("searchPartial")
                    }
                }
                .padding(.horizontal, 10)
                .padding(.bottom, 10)
            }
            .scrollIndicators(.never)
            .onChange(of: selection) { _, index in
                if rows.indices.contains(index) { proxy.scrollTo(rows[index].id) }
            }
        }
    }

    private func subtitle(_ row: SearchResultRow) -> String? {
        guard case .item(.bot(let hit)) = row else { return row.subtitle }
        let preview = roster.bot(named: hit.botName)?.preview.text ?? ""
        return preview.isEmpty ? nil : preview
    }

    private func rowView(_ row: SearchResultRow, selected: Bool) -> some View {
        let subtitle = subtitle(row)
        return Button { open(row) } label: {
            HStack(spacing: 12) {
                leading(row)
                VStack(alignment: .leading, spacing: 1) {
                    Text(row.title)
                        .font(.body)
                        .foregroundStyle(PalTokens.textPrimary)
                        .lineLimit(1)
                    if let subtitle {
                        Text(subtitle)
                            .font(.subheadline)
                            .foregroundStyle(PalTokens.textSecondary)
                            .lineLimit(1)
                    }
                }
                .reportMasked()
                Spacer(minLength: 0)
                if isPreparing(row) { ProgressView().controlSize(.small) }
            }
            .padding(.horizontal, 13)
            .frame(height: 51)
            .background(selected ? PalTokens.selected : .clear, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!row.isOpenable)
        .accessibilityLabel(Text([row.title, subtitle].compactMap { $0 }.joined(separator: ", ")))
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier("searchResult-\(row.accessibilityIdentifier)")
        .id(row.id)
    }

    private func isPreparing(_ row: SearchResultRow) -> Bool {
        guard case .item(.file(let hit)) = row else { return false }
        return files.preparingItemID == hit.itemID
    }

    @ViewBuilder
    private func leading(_ row: SearchResultRow) -> some View {
        if let name = row.botName, let bot = roster.bot(named: name) {
            MacBotAvatar(bot: bot, roster: roster, diameter: 26)
        } else if case .item(.groupChat(let hit)) = row, let room = rooms.room(id: hit.roomID) {
            RoomMemberCluster(room: room, roster: roster, size: MacRoomMetrics.rowBlob, overlap: MacRoomMetrics.rowOverlap, limit: 2)
                .frame(minWidth: 26, minHeight: 26)
        } else if let symbol = row.symbol {
            PalIcon(symbol, ink: .secondary)
                .font(.callout)
                .frame(width: 26, height: 26)
        } else {
            Color.clear.frame(width: 26, height: 26)
        }
    }

    private func move(_ offset: Int) -> KeyPress.Result {
        let count = flatRows.count
        guard count > 0 else { return .handled }
        selection = (selection + offset + count) % count
        return .handled
    }

    private func openSelected() {
        let rows = flatRows
        guard rows.indices.contains(selection), rows[selection].isOpenable else { return }
        open(rows[selection])
    }

    private func open(_ row: SearchResultRow) {
        switch row {
        case .item(let item): router.open(item) { files.open($0) }
        case .setting(let destination):
            let target = SettingsDestination.macTarget(page: destination, query: model.query, availability: hub.availability)
            router.presentSettingsFromSearch(target)
        }
    }
}

private struct MacScopeChips: View {
    let scopes: [SearchScope]
    @Binding var selection: SearchScope

    var body: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 4) {
                ForEach(scopes, id: \.self) { scope in
                    let isSelected = selection == scope
                    Button { selection = scope } label: {
                        Text(scope.title)
                            .font(.subheadline)
                            .foregroundStyle(isSelected ? PalTokens.inverseText : PalTokens.textSecondary)
                            .padding(.horizontal, 11)
                            .frame(height: 24)
                            .background(isSelected ? PalTokens.inverseFill : PalTokens.elevated, in: Capsule())
                            .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(isSelected ? .isSelected : [])
                    .accessibilityIdentifier("searchChips-\(scope.rawValue)")
                }
            }
            .padding(.horizontal, 21)
        }
        .scrollIndicators(.never)
        .padding(.bottom, 8)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("searchChips")
    }
}
#endif
