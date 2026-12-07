import PalChat
import PalDiagnostics
import SwiftUI

struct ChatListEntry {
    let id: String
    let view: AnyView
    private let value: Any
    private let matches: (Any) -> Bool

    init<Content: View & Equatable>(id: String, _ content: Content) {
        self.id = id
        view = AnyView(content)
        value = content
        matches = { ($0 as? Content) == content }
    }

    func isSame(as other: ChatListEntry) -> Bool {
        id == other.id && matches(other.value)
    }
}

struct ChatListSource {
    let ids: [String]
    var unanchored: Set<String> = []
    var messageIDs: [String]?
    let entry: (Int) -> ChatListEntry

    @MainActor static var empty: ChatListSource { ChatListSource(ids: []) { _ in ChatListEntry(id: "", ChatListBlank()) } }
}

struct ChatListInsets: Equatable {
    var top: Double
    var bottom: Double
}

@MainActor
protocol ChatListSurface: AnyObject {
    var viewportSize: CGSize { get }
    var presentedOffset: Double { get }
    func setNeedsLayoutPass()
    func layoutPassNow()
    func apply(documentHeight: Double, insets: ChatListInsets, offset: Double?)
    func adopt(_ cell: ChatListCell)
    func place(_ cell: ChatListCell, frame: CGRect)
    func retire(_ cell: ChatListCell)
}

@MainActor
final class ChatListCoordinator {
    static let overscan = 0.75
    static let retention = 1.5
    static let measurePasses = 8
    static let glideViewports = 2.0

    private(set) var layout = ChatListLayout()
    let control: ChatListControl
    weak var surface: (any ChatListSurface)?
    var reduceMotion = false
    private var source = ChatListSource.empty
    private var environment = EnvironmentValues()
    private var insets = ChatListInsets(top: 0, bottom: 0)
    private var cells: [String: ChatListCell] = [:]
    private var spare: [ChatListCell] = []
    private var dirty = true
    private var glide: ChatListGlide?
    private var glideTicker: Task<Void, Never>?

    init(control: ChatListControl) {
        self.control = control
    }

    func update(source: ChatListSource, insets: ChatListInsets, environment: EnvironmentValues) {
        self.source = source
        self.environment = environment
        if insets != self.insets {
            self.insets = insets
            dirty = true
        }
        if source.ids != layout.ids {
            layout.setRows(source.ids, unanchored: source.unanchored, messageIDs: source.messageIDs)
            dirty = true
        }
        for (id, cell) in cells {
            guard let index = layout.index(of: id) else { continue }
            let entry = source.entry(index)
            if !entry.isSame(as: cell.entry) { layout.invalidate(index) }
            cell.show(entry, root: root(for: entry))
        }
        surface?.setNeedsLayoutPass()
        surface?.layoutPassNow()
    }

    func handle(_ intent: ChatListControl.Intent) {
        let from = surface?.presentedOffset ?? layout.offset
        switch intent {
        case .jumpToBottom(let animated):
            layout.follow()
            startGlide(from: from, duration: animated && !reduceMotion ? 0.35 : nil)
        case .sent(let animated):
            layout.follow()
            let near = abs(layout.offset - from) <= layout.viewport.visibleHeight * Self.glideViewports
            startGlide(from: from, duration: animated && near && !reduceMotion ? 0.35 : nil)
        case .reveal(let id):
            layout.reveal(id)
            startGlide(from: from, duration: reduceMotion ? nil : 0.25)
        }
        dirty = true
        control.publish(layout)
        surface?.setNeedsLayoutPass()
    }

    func userScrolled(to offset: Double) {
        stopGlide()
        layout.userScrolled(to: offset)
        control.publish(layout)
        surface?.setNeedsLayoutPass()
    }

    func reported(_ id: String, size: CGSize) {
        let height = Double(size.height)
        guard abs(Double(size.width) - layout.viewport.width) <= 0.5,
              let index = layout.index(of: id), cells[id] != nil, abs(layout.height(of: index) - height) > 0.25 else { return }
        layout.setHeight(height, at: index)
        dirty = true
        surface?.setNeedsLayoutPass()
    }

    func layoutPass() {
        guard let surface else { return }
        let size = surface.viewportSize
        guard size.width > 0, size.height > 0 else { return }
        let viewport = ChatListViewport(width: size.width, height: size.height, insetTop: insets.top, insetBottom: insets.bottom)
        if viewport != layout.viewport {
            layout.setViewport(viewport)
            dirty = true
        }
        let progress = glide?.advance(to: .now)
        var range = realizedRange(progress: progress)
        for _ in 0..<Self.measurePasses {
            guard measure(range) else { break }
            dirty = true
            range = realizedRange(progress: progress)
        }
        let kept = realizedRange(progress: progress, margin: Self.retention)
        for (id, cell) in cells where !(layout.index(of: id).map(kept.contains) ?? false) {
            cells[id] = nil
            surface.retire(cell)
            spare.append(cell)
        }
        let offset = presentedTarget(progress: progress)
        if dirty || glide != nil { ChatOpenMetrics.positionWrite() }
        surface.apply(documentHeight: layout.documentHeight, insets: insets, offset: dirty || glide != nil ? offset : nil)
        dirty = false
        for index in kept {
            guard let cell = cells[layout.ids[index]] else { continue }
            surface.place(cell, frame: CGRect(x: 0, y: layout.top(of: index), width: size.width, height: layout.height(of: index)))
        }
        finishLayout(progress: progress)
    }

    private func finishLayout(progress: Double?) {
        if progress == 1 { stopGlide() }
        if glide == nil { layout.normalizeAnchor() }
        control.publish(layout)
    }

    private func presentedTarget(progress: Double?) -> Double {
        guard let glide, let progress else { return layout.offset }
        return min(max(glide.offset(toward: layout.offset, progress: progress), layout.minOffset), layout.maxOffset)
    }

    private func realizedRange(progress: Double?, margin factor: Double = ChatListCoordinator.overscan) -> Range<Int> {
        let offset = presentedTarget(progress: progress)
        let margin = layout.viewport.height * factor
        return layout.indices(from: offset - margin, to: offset + layout.viewport.height + margin)
    }

    private func measure(_ range: Range<Int>) -> Bool {
        let width = layout.viewport.width
        var changed = false
        for index in range {
            let id = layout.ids[index]
            let cell = cells[id] ?? realize(index)
            guard layout.needsMeasure(index) || cell.measuredWidth != width else { continue }
            changed = layout.setHeight(cell.measure(width: width), at: index) || changed
        }
        return changed
    }

    private func realize(_ index: Int) -> ChatListCell {
        let entry = source.entry(index)
        ChatOpenMetrics.rowLaidOut(entry.id)
        let cell = spare.popLast() ?? ChatListCell(entry: entry, root: root(for: entry))
        cell.show(entry, root: root(for: entry))
        cell.measuredWidth = -1
        cells[entry.id] = cell
        surface?.adopt(cell)
        return cell
    }

    private func root(for entry: ChatListEntry) -> AnyView {
        let id = entry.id
        return AnyView(
            ChatListCellLayout { entry.view }
                .onGeometryChange(for: CGSize.self) { $0.size } action: { [weak self] size in
                    self?.reported(id, size: size)
                }
                .environment(\.self, environment)
                .id(id)
        )
    }

    private func startGlide(from: Double, duration: Double?) {
        stopGlide()
        guard let duration, abs(layout.offset - from) > 0.5 else { return }
        glide = ChatListGlide(from: from, duration: duration)
        glideTicker = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                guard let self, glide != nil else { return }
                dirty = true
                guard let surface, surface.viewportSize.width > 0, surface.viewportSize.height > 0 else {
                    stopGlide()
                    return
                }
                surface.setNeedsLayoutPass()
                surface.layoutPassNow()
                try? await Task.sleep(for: .milliseconds(8))
            }
        }
    }

    private func stopGlide() {
        glideTicker?.cancel()
        glideTicker = nil
        glide = nil
    }
}

struct ChatListGlide {
    let from: Double
    let duration: Double
    private var lastFrame: ContinuousClock.Instant?
    private var elapsed = 0.0

    init(from: Double, duration: Double) {
        self.from = from
        self.duration = duration
    }

    mutating func advance(to frame: ContinuousClock.Instant) -> Double {
        defer { lastFrame = frame }
        guard let lastFrame else { return 0 }
        // A delayed layout must not consume the whole animation before drawing an intermediate position.
        elapsed += min(0.08, max(0, lastFrame.duration(to: frame) / .seconds(1)))
        return min(1, elapsed / duration)
    }

    func offset(toward target: Double, progress t: Double) -> Double {
        let eased = t < 0.5 ? 2 * t * t : 1 - pow(-2 * t + 2, 2) / 2
        return from + (target - from) * eased
    }
}

struct ChatListCellLayout: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let size = subviews.first?.sizeThatFits(ProposedViewSize(width: proposal.width, height: nil)) ?? .zero
        return CGSize(width: proposal.width ?? size.width, height: size.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, anchor: .topLeading, proposal: ProposedViewSize(width: bounds.width, height: nil))
    }
}

struct ChatListBlank: View, Equatable {
    var body: some View { EmptyView() }
}
