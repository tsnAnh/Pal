import SwiftUI
#if os(iOS)
import UIKit
#endif

public struct FloatingBarMargins: Equatable, Sendable {
    public let edge: CGFloat
    public let bottom: CGFloat

    public static func resolve(containerRadius: CGFloat, barHeight: CGFloat, keyboardVisible: Bool) -> FloatingBarMargins {
        let minimum = PalMetrics.floatingBarMinimumMargin
        let concentric = max(containerRadius - barHeight / 2, minimum)
        return FloatingBarMargins(edge: concentric, bottom: keyboardVisible ? minimum : concentric)
    }
}

extension EnvironmentValues {
    @Entry public var floatingBarMargins: FloatingBarMargins?
}

public extension View {
    func palFloatingBottomBar<Bar: View>(@ViewBuilder content: () -> Bar) -> some View {
        modifier(FloatingBottomBarHost(bar: content()))
    }
}

private struct FloatingBottomBarHost<Bar: View>: ViewModifier {
    let bar: Bar

    #if os(iOS)
    @State private var container = ContainerCornerCache.last ?? ContainerCorner(radius: 0, keyboardOverlap: 0)

    private var margins: FloatingBarMargins {
        .resolve(
            containerRadius: container.radius,
            barHeight: PalMetrics.floatingBarHeight,
            keyboardVisible: container.keyboardOverlap > 0.5
        )
    }

    func body(content: Content) -> some View {
        content
            .palSafeAreaBar(edge: .bottom) {
                bar
                    .environment(\.floatingBarMargins, margins)
                    .ignoresSafeArea(.container, edges: .bottom)
            }
            .background {
                ContainerCornerProbe { corner in
                    ContainerCornerCache.last = corner
                    if container != corner { container = corner }
                }
                .ignoresSafeArea(.container)
                .accessibilityHidden(true)
            }
    }
    #else
    func body(content: Content) -> some View {
        content.palSafeAreaBar(edge: .bottom) { bar }
    }
    #endif
}

#if os(iOS)
private struct ContainerCorner: Equatable {
    let radius: CGFloat
    let keyboardOverlap: CGFloat
}

@MainActor
private enum ContainerCornerCache {
    static var last: ContainerCorner?
}

private struct ContainerCornerProbe: UIViewRepresentable {
    let report: (ContainerCorner) -> Void

    func makeUIView(context: Context) -> ContainerCornerProbeView {
        ContainerCornerProbeView()
    }

    func updateUIView(_ view: ContainerCornerProbeView, context: Context) {
        view.report = report
    }
}

private final class ContainerCornerProbeView: UIView {
    var report: ((ContainerCorner) -> Void)?
    private var reported: ContainerCorner?

    init() {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        cornerConfiguration = .uniformCorners(radius: .containerConcentric())
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) is not supported")
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard let window else { return }
        let keyboardOverlap = max(window.bounds.maxY - convert(bounds, to: window).maxY, 0)
        let restingRadius = keyboardOverlap > 0.5 ? (reported ?? ContainerCornerCache.last)?.radius : nil
        let corner = ContainerCorner(
            radius: restingRadius ?? effectiveRadius(corner: [.bottomLeft, .bottomRight]),
            keyboardOverlap: keyboardOverlap
        )
        guard corner != reported else { return }
        reported = corner
        DispatchQueue.main.async { [weak self] in self?.report?(corner) }
    }
}
#endif
