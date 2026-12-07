import PalChat
import SwiftUI

#if os(iOS)
import UIKit

typealias ChatListHostingController = UIHostingController<AnyView>
#else
import AppKit

typealias ChatListHostingController = NSHostingController<AnyView>
#endif

@MainActor
final class ChatListCell {
    let controller: ChatListHostingController
    private(set) var entry: ChatListEntry
    var measuredWidth = -1.0

    init(entry: ChatListEntry, root: AnyView) {
        self.entry = entry
        controller = ChatListHostingController(rootView: root)
        controller.sizingOptions = []
        controller.safeAreaRegions = []
        #if os(iOS)
        controller.view.backgroundColor = .clear
        #endif
    }

    func show(_ next: ChatListEntry, root: AnyView) {
        entry = next
        controller.rootView = root
    }

    func measure(width: Double) -> Double {
        measuredWidth = width
        let size = controller.sizeThatFits(in: CGSize(width: width, height: .greatestFiniteMagnitude))
        return Double(size.height)
    }
}

struct ChatListView: View {
    let control: ChatListControl
    let source: ChatListSource
    var extraBottomInset: Double = 0

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        GeometryReader { proxy in
            ChatListRepresentable(
                control: control,
                source: source,
                insets: ChatListInsets(top: Double(proxy.safeAreaInsets.top), bottom: Double(proxy.safeAreaInsets.bottom) + extraBottomInset),
                reduceMotion: reduceMotion
            )
            .ignoresSafeArea()
        }
    }
}

#if os(iOS)
private struct ChatListRepresentable: UIViewRepresentable {
    let control: ChatListControl
    let source: ChatListSource
    let insets: ChatListInsets
    let reduceMotion: Bool

    func makeCoordinator() -> ChatListCoordinator { ChatListCoordinator(control: control) }

    func makeUIView(context: Context) -> ChatListScrollView {
        let view = ChatListScrollView(coordinator: context.coordinator)
        control.attach(context.coordinator)
        return view
    }

    func updateUIView(_ view: ChatListScrollView, context: Context) {
        context.coordinator.reduceMotion = reduceMotion
        context.coordinator.update(source: source, insets: insets, environment: context.environment)
    }
}

final class ChatListScrollView: UIScrollView, UIScrollViewDelegate, ChatListSurface {
    private let coordinator: ChatListCoordinator
    private var applying = false

    init(coordinator: ChatListCoordinator) {
        self.coordinator = coordinator
        super.init(frame: .zero)
        delegate = self
        contentInsetAdjustmentBehavior = .never
        keyboardDismissMode = .interactive
        alwaysBounceVertical = true
        showsHorizontalScrollIndicator = false
        backgroundColor = .clear
        topEdgeEffect.style = .soft
        bottomEdgeEffect.style = .soft
        coordinator.surface = self
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    override func layoutSubviews() {
        applying = true
        super.layoutSubviews()
        applying = false
        coordinator.layoutPass()
    }

    var viewportSize: CGSize { bounds.size }
    var presentedOffset: Double { Double(contentOffset.y) }
    var isUserInteracting: Bool { isTracking || isDragging || isDecelerating }

    func setNeedsLayoutPass() { setNeedsLayout() }

    func layoutPassNow() { layoutIfNeeded() }

    func apply(documentHeight: Double, insets: ChatListInsets, offset: Double?) {
        applying = true
        defer { applying = false }
        let inset = UIEdgeInsets(top: insets.top, left: 0, bottom: insets.bottom, right: 0)
        if contentInset != inset {
            contentInset = inset
            verticalScrollIndicatorInsets = inset
        }
        let size = CGSize(width: bounds.width, height: documentHeight)
        if contentSize != size { contentSize = size }
        if let offset, abs(Double(contentOffset.y) - offset) > 0.01 { contentOffset = CGPoint(x: 0, y: offset) }
    }

    func adopt(_ cell: ChatListCell) {
        if cell.controller.view.superview !== self { addSubview(cell.controller.view) }
    }

    func place(_ cell: ChatListCell, frame: CGRect) {
        if cell.controller.view.frame != frame { cell.controller.view.frame = frame }
    }

    func retire(_ cell: ChatListCell) {
        cell.controller.view.removeFromSuperview()
    }

    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        guard !applying else { return }
        coordinator.userScrolled(to: Double(contentOffset.y))
    }
}
#else
private struct ChatListRepresentable: NSViewRepresentable {
    let control: ChatListControl
    let source: ChatListSource
    let insets: ChatListInsets
    let reduceMotion: Bool

    func makeCoordinator() -> ChatListCoordinator { ChatListCoordinator(control: control) }

    func makeNSView(context: Context) -> ChatListScrollView {
        let view = ChatListScrollView(coordinator: context.coordinator)
        control.attach(context.coordinator)
        return view
    }

    func updateNSView(_ view: ChatListScrollView, context: Context) {
        context.coordinator.reduceMotion = reduceMotion
        context.coordinator.update(source: source, insets: insets, environment: context.environment)
    }
}

final class ChatListDocumentView: NSView {
    override var isFlipped: Bool { true }
}

final class ChatListScrollView: NSScrollView, ChatListSurface {
    private let coordinator: ChatListCoordinator
    private let document = ChatListDocumentView()
    private var applying = false
    private var liveScrolling = false
    private var wheeling = false

    init(coordinator: ChatListCoordinator) {
        self.coordinator = coordinator
        super.init(frame: .zero)
        drawsBackground = false
        hasVerticalScroller = true
        hasHorizontalScroller = false
        autohidesScrollers = true
        automaticallyAdjustsContentInsets = false
        verticalScrollElasticity = .allowed
        documentView = document
        contentView.postsBoundsChangedNotifications = true
        let center = NotificationCenter.default
        center.addObserver(self, selector: #selector(boundsChanged), name: NSView.boundsDidChangeNotification, object: contentView)
        center.addObserver(self, selector: #selector(liveScrollBegan), name: NSScrollView.willStartLiveScrollNotification, object: self)
        center.addObserver(self, selector: #selector(liveScrollEnded), name: NSScrollView.didEndLiveScrollNotification, object: self)
        coordinator.surface = self
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    override func layout() {
        applying = true
        super.layout()
        applying = false
        coordinator.layoutPass()
    }

    override func tile() {
        let outer = applying
        applying = true
        super.tile()
        applying = outer
    }

    var viewportSize: CGSize { contentView.bounds.size }
    var presentedOffset: Double { Double(contentView.bounds.origin.y) }
    var isUserInteracting: Bool { liveScrolling || wheeling }

    override func scrollWheel(with event: NSEvent) {
        wheeling = true
        defer { wheeling = false }
        super.scrollWheel(with: event)
    }

    override func scroll(_ clipView: NSClipView, to point: NSPoint) {
        guard applying || isUserInteracting || Self.isUserEvent(NSApp.currentEvent) else { return }
        super.scroll(clipView, to: point)
    }

    private static func isUserEvent(_ event: NSEvent?) -> Bool {
        guard let event else { return false }
        return [.keyDown, .leftMouseDown, .leftMouseDragged, .scrollWheel].contains(event.type)
    }

    func setNeedsLayoutPass() { needsLayout = true }

    func layoutPassNow() { layoutSubtreeIfNeeded() }

    func apply(documentHeight: Double, insets: ChatListInsets, offset: Double?) {
        applying = true
        defer { applying = false }
        let inset = NSEdgeInsets(top: insets.top, left: 0, bottom: insets.bottom, right: 0)
        if contentInsets.top != inset.top || contentInsets.bottom != inset.bottom {
            contentInsets = inset
            scrollerInsets = inset
        }
        let frame = CGRect(x: 0, y: 0, width: contentView.bounds.width, height: documentHeight)
        if document.frame != frame { document.frame = frame }
        guard let offset, abs(Double(contentView.bounds.origin.y) - offset) > 0.01 else { return }
        contentView.scroll(to: CGPoint(x: 0, y: offset))
        reflectScrolledClipView(contentView)
    }

    func adopt(_ cell: ChatListCell) {
        if cell.controller.view.superview !== document { document.addSubview(cell.controller.view) }
    }

    func place(_ cell: ChatListCell, frame: CGRect) {
        if cell.controller.view.frame != frame { cell.controller.view.frame = frame }
    }

    func retire(_ cell: ChatListCell) {
        cell.controller.view.removeFromSuperview()
    }

    @objc private func boundsChanged() {
        guard !applying else { return }
        coordinator.userScrolled(to: Double(contentView.bounds.origin.y))
    }

    @objc private func liveScrollBegan() { liveScrolling = true }

    @objc private func liveScrollEnded() { liveScrolling = false }
}
#endif
