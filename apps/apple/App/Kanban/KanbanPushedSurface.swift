import PalDesign
import PalKanban
import PalTransport
import SwiftUI

struct KanbanPushedSurface: View {
    @State private var store: KanbanStore
    @State private var selected: String?
    let roster: RosterModel
    let back: () -> Void

    @Environment(\.scenePhase) private var scenePhase

    init(connection: ConnectionModel, roster: RosterModel, back: @escaping () -> Void) {
        _store = State(initialValue: KanbanStore.live(connection: connection)) // perf-lint: ok three reference fields, no I/O; same as KanbanSurface
        self.roster = roster
        self.back = back
    }

    var body: some View {
        let target = KanbanFollowTarget(board: selected, isActive: scenePhase == .active)
        let kanbanRoster = roster.kanbanRoster
        KanbanBoardsView(store: store, selected: $selected, close: nil, back: back)
            .environment(\.sheetChromeHostedInNavigation, true)
            .environment(\.kanbanRoster, kanbanRoster)
            .tint(.primary)
            .task(id: target) {
                guard let board = target.followedBoard else { return }
                await store.poll(board: board)
            }
    }
}
