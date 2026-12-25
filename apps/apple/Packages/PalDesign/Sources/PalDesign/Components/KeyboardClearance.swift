#if os(iOS)
import SwiftUI
import UIKit

public extension View {
    func palKeyboardClearance() -> some View {
        modifier(KeyboardClearance())
    }
}

private struct KeyboardClearance: ViewModifier {
    @State private var overlap: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .safeAreaPadding(.bottom, overlap)
            .background {
                KeyboardOverlapProbe { next in
                    if abs(next - overlap) > 0.5 { overlap = next }
                }
                .ignoresSafeArea(.container)
                .accessibilityHidden(true)
            }
    }
}

private struct KeyboardOverlapProbe: UIViewRepresentable {
    let report: (CGFloat) -> Void

    func makeUIView(context: Context) -> KeyboardOverlapProbeView {
        KeyboardOverlapProbeView()
    }

    func updateUIView(_ view: KeyboardOverlapProbeView, context: Context) {
        view.report = report
    }
}

private final class KeyboardOverlapProbeView: UIView {
    var report: ((CGFloat) -> Void)?
    private var dockedKeyboardTop: CGFloat?
    private var reported: CGFloat = 0

    init() {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        NotificationCenter.default.addObserver(
            self, selector: #selector(keyboardWillChangeFrame(_:)), name: UIResponder.keyboardWillChangeFrameNotification, object: nil
        )
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) is not supported")
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        publish()
    }

    @objc private func keyboardWillChangeFrame(_ note: Notification) {
        guard let screen = window?.screen, let frame = (note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? NSValue)?.cgRectValue
        else { return }
        let docked = frame.maxY >= screen.bounds.maxY - 0.5 && frame.minY < screen.bounds.maxY - 0.5
        dockedKeyboardTop = docked ? frame.minY : nil
        publish()
    }

    private func publish() {
        guard let window else { return }
        let bottom = convert(bounds, to: window.screen.coordinateSpace).maxY
        let next = dockedKeyboardTop.map { max(bottom - $0, 0) } ?? 0
        guard next != reported else { return }
        reported = next
        let report = report
        DispatchQueue.main.async { report?(next) }
    }
}
#endif
