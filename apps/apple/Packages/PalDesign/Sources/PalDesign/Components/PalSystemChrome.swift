import SwiftUI

public struct PalGlassContainer<Content: View>: View {
    private let spacing: CGFloat?
    private let content: Content

    public init(spacing: CGFloat? = nil, @ViewBuilder content: () -> Content) {
        self.spacing = spacing
        self.content = content()
    }

    @ViewBuilder
    public var body: some View {
        #if os(macOS)
        if #available(macOS 26, *) {
            GlassEffectContainer(spacing: spacing) { content }
        } else {
            content
        }
        #else
        GlassEffectContainer(spacing: spacing) { content }
        #endif
    }
}

public struct PalCloseButton: View {
    private let action: () -> Void

    public init(action: @escaping () -> Void) {
        self.action = action
    }

    @ViewBuilder
    public var body: some View {
        #if os(macOS)
        if #available(macOS 26, *) {
            Button(role: .close, action: action)
        } else {
            Button("Close", role: .cancel, action: action)
                .palCancelShortcut()
        }
        #else
        Button(role: .close, action: action)
        #endif
    }
}

#if os(iOS)
public struct PalToolbarSpacer: ToolbarContent {
    private let placement: ToolbarItemPlacement

    public init(placement: ToolbarItemPlacement) {
        self.placement = placement
    }

    public var body: some ToolbarContent {
        ToolbarSpacer(.fixed, placement: placement)
    }
}
#endif

public extension View {
    @ViewBuilder
    func palPrincipalToolbarItem<Item: View>(
        isPresented: Bool = true,
        @ViewBuilder _ item: () -> Item
    ) -> some View {
        let item = item()
        if #available(macOS 26, *) {
            toolbar {
                if isPresented {
                    ToolbarItem(placement: .principal) { item }.sharedBackgroundVisibility(.hidden)
                }
            }
        } else {
            toolbar {
                if isPresented {
                    ToolbarItem(placement: .principal) { item }
                }
            }
        }
    }
}

public extension View {
    @ViewBuilder
    func palSafeAreaBar<Bar: View>(
        edge: VerticalEdge,
        alignment: HorizontalAlignment = .center,
        spacing: CGFloat? = nil,
        @ViewBuilder content: () -> Bar
    ) -> some View {
        #if os(macOS)
        if #available(macOS 26, *) {
            safeAreaBar(edge: edge, alignment: alignment, spacing: spacing, content: content)
        } else {
            safeAreaInset(edge: edge, alignment: alignment, spacing: spacing, content: content)
        }
        #else
        safeAreaBar(edge: edge, alignment: alignment, spacing: spacing, content: content)
        #endif
    }

    @ViewBuilder
    func palHardScrollEdge(for edges: Edge.Set) -> some View {
        #if os(macOS)
        if #available(macOS 26, *) {
            scrollEdgeEffectStyle(.hard, for: edges)
        } else {
            self
        }
        #else
        scrollEdgeEffectStyle(.hard, for: edges)
        #endif
    }

    @ViewBuilder
    func palSoftScrollEdge(for edges: Edge.Set) -> some View {
        #if os(macOS)
        if #available(macOS 26, *) {
            scrollEdgeEffectStyle(.soft, for: edges)
        } else {
            self
        }
        #else
        scrollEdgeEffectStyle(.soft, for: edges)
        #endif
    }

    @ViewBuilder
    func palHiddenScrollEdge(for edges: Edge.Set) -> some View {
        #if os(macOS)
        if #available(macOS 26, *) {
            scrollEdgeEffectHidden(true, for: edges)
        } else {
            self
        }
        #else
        scrollEdgeEffectHidden(true, for: edges)
        #endif
    }

    func palHorizontalEdgeFade(width: CGFloat = 32) -> some View {
        modifier(HorizontalEdgeFade(width: width))
    }
}

private struct ScrollOverflow: Hashable {
    var leading: CGFloat
    var trailing: CGFloat
}

private struct HorizontalEdgeFade: ViewModifier {
    let width: CGFloat
    @State private var overflow = ScrollOverflow(leading: 0, trailing: 0)

    func body(content: Content) -> some View {
        content
            .onScrollGeometryChange(for: ScrollOverflow.self) { geometry in
                let leading = geometry.contentOffset.x + geometry.contentInsets.leading
                let trailing = geometry.contentSize.width + geometry.contentInsets.trailing
                    - geometry.containerSize.width - geometry.contentOffset.x
                return ScrollOverflow(leading: min(max(leading, 0), width), trailing: min(max(trailing, 0), width))
            } action: { _, new in
                overflow = new
            }
            .mask {
                HStack(spacing: 0) {
                    LinearGradient(
                        colors: [.black.opacity(1 - overflow.leading / width), .black], startPoint: .leading, endPoint: .trailing
                    )
                    .frame(width: width)
                    Rectangle()
                    LinearGradient(
                        colors: [.black, .black.opacity(1 - overflow.trailing / width)], startPoint: .leading, endPoint: .trailing
                    )
                    .frame(width: width)
                }
            }
    }
}
