import SwiftUI
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

extension View {
    func reportMasked(_ kind: ReportMaskRegistry.Kind = .text) -> some View {
        background { ReportMaskAnchor(kind: kind).allowsHitTesting(false) }
    }
}

#if os(iOS)
private struct ReportMaskAnchor: UIViewRepresentable {
    let kind: ReportMaskRegistry.Kind

    func makeUIView(context: Context) -> ReportAnchorView { ReportAnchorView(kind: kind) }

    func updateUIView(_ view: ReportAnchorView, context: Context) {}
}

private final class ReportAnchorView: UIView {
    private let kind: ReportMaskRegistry.Kind
    private let id = UUID()

    init(kind: ReportMaskRegistry.Kind) {
        self.kind = kind
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        isAccessibilityElement = false
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        guard window != nil else {
            ReportMaskRegistry.shared.unregister(id)
            return
        }
        ReportMaskRegistry.shared.register(id, kind: kind, owner: self) { [weak self] window in
            guard let self, self.window === window, !self.isHidden else { return nil }
            return self.convert(self.bounds, to: nil)
        }
    }
}
#elseif os(macOS)
private struct ReportMaskAnchor: NSViewRepresentable {
    let kind: ReportMaskRegistry.Kind

    func makeNSView(context: Context) -> ReportAnchorView { ReportAnchorView(kind: kind) }

    func updateNSView(_ view: ReportAnchorView, context: Context) {}
}

private final class ReportAnchorView: NSView {
    private let kind: ReportMaskRegistry.Kind
    private let id = UUID()

    init(kind: ReportMaskRegistry.Kind) {
        self.kind = kind
        super.init(frame: .zero)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        guard window != nil else {
            ReportMaskRegistry.shared.unregister(id)
            return
        }
        ReportMaskRegistry.shared.register(id, kind: kind, owner: self) { [weak self] window in
            guard let self, self.window === window, !self.isHiddenOrHasHiddenAncestor, let content = window.contentView else { return nil }
            let rect = self.convert(self.bounds, to: content)
            if content.isFlipped { return rect }
            return CGRect(x: rect.minX, y: content.bounds.height - rect.maxY, width: rect.width, height: rect.height)
        }
    }
}
#endif
