import SwiftUI

public extension View {
    @ViewBuilder
    func palClearGlass<S: Shape>(_ shape: S, interactive: Bool = true) -> some View {
        #if os(macOS)
        if #available(macOS 26, *) {
            glassEffect(interactive ? Glass.clear.interactive() : Glass.clear, in: shape)
        } else {
            background(.ultraThinMaterial, in: shape)
        }
        #else
        glassEffect(interactive ? Glass.clear.interactive() : Glass.clear, in: shape)
        #endif
    }
}

public struct PalClearGlassIconButton: View {
    public let systemName: String
    public let label: LocalizedStringKey
    public let identifier: String
    public let diameter: CGFloat
    public let action: () -> Void

    public init(
        systemName: String,
        label: LocalizedStringKey,
        identifier: String,
        diameter: CGFloat = 34,
        action: @escaping () -> Void
    ) {
        self.systemName = systemName
        self.label = label
        self.identifier = identifier
        self.diameter = diameter
        self.action = action
    }

    public var body: some View {
        Button(action: action) {
            PalIcon(systemName)
                .font(.system(size: diameter * 0.42, weight: .medium))
                .frame(width: diameter, height: diameter)
                .palClearGlass(Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(label))
        .accessibilityIdentifier(identifier)
    }
}

public struct ClearGlassSearchField: View {
    @Binding public var text: String
    public let prompt: String
    public let accessibilityLabel: String
    public let accessibilityIdentifier: String
    public let height: CGFloat
    private let focus: FocusState<Bool>.Binding?

    public init(
        text: Binding<String>, prompt: String, accessibilityLabel: String, accessibilityIdentifier: String,
        height: CGFloat = 38, focus: FocusState<Bool>.Binding? = nil
    ) {
        _text = text
        self.prompt = prompt
        self.accessibilityLabel = accessibilityLabel
        self.accessibilityIdentifier = accessibilityIdentifier
        self.height = height
        self.focus = focus
    }

    public var body: some View {
        PalGlassTextField(
            accessibilityLabel, text: $text, prompt: Text(prompt), icon: "magnifyingglass",
            identifier: accessibilityIdentifier, minHeight: height, focus: focus
        )
    }
}
