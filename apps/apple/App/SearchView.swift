import PalDesign
import PalRoster
import SwiftUI

struct SearchHost: View {
    @LazyState private var model: SearchModel
    @State private var files: SearchFileOpener
    let roster: RosterModel
    let router: AppRouter

    init(roster: RosterModel, router: AppRouter, services: BotsServices) {
        _model = LazyState { SearchModel(roster: roster) }
        _files = State(initialValue: SearchFileOpener(services: services))
        self.roster = roster
        self.router = router
    }

    var body: some View {
        SheetChrome(
            surface: .canvas,
            accessibilityIdentifier: "searchScreen",
            leadingAccessibilityIdentifier: "searchClose",
            onLeading: { router.closeSearch() },
            content: { SearchView(model: model, roster: roster, router: router, files: files) }
        )
    }
}

struct SearchView: View {
    @Bindable var model: SearchModel
    let roster: RosterModel
    let router: AppRouter
    let files: SearchFileOpener

    @Environment(\.hermesTheme) private var theme
    @Environment(RoomsModel.self) private var rooms
    @Environment(SettingsHub.self) private var hub

    private var chips: [FilterChipItem<SearchScope>] {
        SearchScope.allCases.map { FilterChipItem(id: $0, title: $0.title) }
    }

    var body: some View {
        results
            .palSoftScrollEdge(for: [.top, .bottom])
            .palSafeAreaBar(edge: .top, spacing: 0) {
                FilterChipBar(items: chips, selection: $model.scope, accessibilityIdentifier: "searchChips")
                    .padding(.top, 4)
                    .padding(.bottom, 6)
            }
            .palFloatingBottomBar {
                FloatingSearchBar(
                    text: $model.query,
                    accessibilityLabel: String(localized: "Search"),
                    accessibilityIdentifier: "searchField",
                    autoFocus: true
                )
            }
            .palScreenBackground(Color(theme.palette.canvas))
            .task { model.start() }
            .onDisappear { model.stop() }
            .searchFilePresentation(files)
    }

    @ViewBuilder
    private var results: some View {
        let settings = SettingsDestination.searchResults(for: model.query, availability: hub.availability)
        let rows = SearchResults.sections(items: model.items, settings: settings, scope: model.scope, query: model.query).flatMap(\.rows)
        if rows.isEmpty, !model.isLoading, !model.isIdleQuery {
            ContentUnavailableView.search(text: model.query)
                .frame(maxHeight: .infinity)
        } else {
            ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(rows) { row in
                        Button { open(row) } label: {
                            SearchRowView(row: row, roster: roster, rooms: rooms, isPreparing: isPreparing(row))
                        }
                        .buttonStyle(.plain)
                        .disabled(!row.isOpenable)
                        .accessibilityIdentifier("searchResult-\(row.accessibilityIdentifier)")
                    }
                    if model.hasFailures {
                        Text("Some results couldn't load.")
                            .hermesText(.footnoteCaption)
                            .foregroundStyle(Color(theme.palette.textSecondary))
                            .padding(.vertical, 16)
                            .accessibilityIdentifier("searchPartial")
                    }
                }
            }
            .scrollDismissesKeyboard(.interactively)
        }
    }

    private func isPreparing(_ row: SearchResultRow) -> Bool {
        guard case .item(.file(let hit)) = row else { return false }
        return files.preparingItemID == hit.itemID
    }

    private func open(_ row: SearchResultRow) {
        switch row {
        case .item(let item): router.open(item) { files.open($0) }
        case .setting(let destination): router.presentSettingsFromSearch(destination)
        }
    }

    static func identifier(of item: SearchItem) -> String {
        switch item {
        case .bot(let hit): "bot-\(hit.botName)"
        case .message(let hit): "message-\(hit.botName)"
        case .groupChat(let hit): "group-\(hit.roomID)"
        case .file(let hit): "file-\(hit.itemID)"
        case .routine(let hit): "routine-\(hit.jobID)"
        }
    }
}

private struct SearchRowView: View {
    let row: SearchResultRow
    let roster: RosterModel
    let rooms: RoomsModel
    let isPreparing: Bool

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: 15) {
            leading
            VStack(alignment: .leading, spacing: PalMetrics.homeRowTextGap) {
                Text(row.title)
                    .hermesText(.botName)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(1)
                if let subtitle = row.subtitle {
                    Text(subtitle)
                        .hermesText(.botPreview)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .lineLimit(2)
                }
            }
            .reportMasked()
            Spacer(minLength: 8)
            if isPreparing {
                ProgressView().controlSize(.small)
            } else {
                Text(row.kindLabel)
                    .hermesText(.timestamp)
                    .foregroundStyle(Color(theme.palette.textTertiary))
            }
        }
        .padding(.horizontal, PalMetrics.homeRowInset)
        .frame(minHeight: PalMetrics.homeRowPitch)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var leading: some View {
        if let botName = row.botName, let bot = roster.bot(named: botName) {
            BotRowAvatar(bot: bot, activity: .idle, mood: .idle, showsPrimaryBadge: false)
        } else if case .item(.groupChat(let hit)) = row, let room = rooms.room(id: hit.roomID) {
            RoomFace(room: room, roster: roster, diameter: PalMetrics.homeRowAvatarSlot)
        } else if let symbol = row.symbol {
            PalIcon(symbol, ink: .secondary)
                .font(.title3.weight(.light))
                .frame(width: PalMetrics.homeRowAvatarSlot, height: PalMetrics.homeRowAvatarSlot)
        } else {
            Color.clear.frame(width: PalMetrics.homeRowAvatarSlot, height: PalMetrics.homeRowAvatarSlot)
        }
    }
}
