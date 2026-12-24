import SwiftUI

public enum SheetLeadingButton: Sendable {
    case close
    case back
    case done

    var systemName: String {
        switch self {
        case .close: "xmark"
        case .back: "chevron.left"
        case .done: "checkmark"
        }
    }

    var accessibilityLabel: String {
        switch self {
        case .close: "Close"
        case .back: "Back"
        case .done: "Done"
        }
    }

    var identifierSuffix: String {
        switch self {
        case .close, .done: "close"
        case .back: "back"
        }
    }
}

public struct SheetGlassButton: View {
    public let leading: SheetLeadingButton
    public let clear: Bool
    public let escapes: Bool
    public let accessibilityIdentifier: String
    public let action: () -> Void

    public init(
        leading: SheetLeadingButton = .close, clear: Bool = false, escapes: Bool = true,
        accessibilityIdentifier: String, action: @escaping () -> Void
    ) {
        self.leading = leading
        self.clear = clear
        self.escapes = escapes
        self.accessibilityIdentifier = accessibilityIdentifier
        self.action = action
    }

    public var body: some View {
        Button(action: action) {
            PalIcon(leading.systemName, ink: .secondary)
                .font(.ramp(iOS: .subheadline, mac: .title3))
                .frame(width: PalMetrics.sheetGlassButtonSize, height: PalMetrics.sheetGlassButtonSize)
                .modifier(SheetGlassSurface(clear: clear))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .modifier(EscapeShortcut(enabled: escapes, leading: leading, action: action))
        .accessibilityLabel(Text(leading.accessibilityLabel))
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}

public struct SheetTextButton: View {
    public let title: String
    public let leading: SheetLeadingButton
    public let escapes: Bool
    public let accessibilityIdentifier: String
    public let action: () -> Void

    @Environment(\.hermesTheme) private var theme

    public init(
        _ title: String, leading: SheetLeadingButton, escapes: Bool = true, accessibilityIdentifier: String, action: @escaping () -> Void
    ) {
        self.title = title
        self.leading = leading
        self.escapes = escapes
        self.accessibilityIdentifier = accessibilityIdentifier
        self.action = action
    }

    public var body: some View {
        Button(action: action) {
            HStack(spacing: 4) {
                if leading == .back {
                    PalIcon("chevron.left", ink: .secondary).font(.footnote.weight(.semibold)).accessibilityHidden(true)
                }
                Text(title).lineLimit(1)
            }
            .fixedSize(horizontal: true, vertical: false)
            .font(.ramp(iOS: .body, mac: .callout))
            .foregroundStyle(Color(theme.palette.textSecondary))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .modifier(EscapeShortcut(enabled: escapes, leading: leading, action: action))
        .accessibilityLabel(Text(title))
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}

private struct EscapeShortcut: ViewModifier {
    let enabled: Bool
    let leading: SheetLeadingButton
    let action: () -> Void

    @Environment(\.escapeHostLayer) private var hostLayer

    func body(content: Content) -> some View {
        if !enabled {
            content
        } else if let hostLayer {
            if leading == .back {
                content.palEscape(hostLayer, nested: true, dismiss: action)
            } else {
                content
            }
        } else {
            content.keyboardShortcut(.cancelAction)
        }
    }
}

private struct SheetGlassSurface: ViewModifier {
    let clear: Bool

    func body(content: Content) -> some View {
        if clear {
            content.palClearGlass(Circle())
        } else {
            content.palGlass(Circle())
        }
    }
}

#if os(iOS)
public struct SheetCloseButton: View {
    public let accessibilityIdentifier: String
    public let role: ButtonRole
    public let action: () -> Void

    public init(accessibilityIdentifier: String, role: ButtonRole = .close, action: @escaping () -> Void) {
        self.accessibilityIdentifier = accessibilityIdentifier
        self.role = role
        self.action = action
    }

    public var body: some View {
        Button(role: role, action: action)
            .accessibilityIdentifier(accessibilityIdentifier)
            .tint(.primary)
    }
}
#endif

public enum SheetTitleAlignment: Sendable {
    case centered
    case afterLeadingButton
}

public enum SheetHeaderStyle: Sendable {
    case standard
    case toolbarRow
    case stepper

    public var topPadding: CGFloat {
        switch self {
        case .standard: PalMetrics.sheetHeaderTopPadding
        case .toolbarRow: Self.toolbarRowTopPadding
        case .stepper: PalMetrics.stepperHeaderTopPadding
        }
    }

    public var bottomGap: CGFloat {
        switch self {
        case .standard: PalMetrics.sheetHeaderBottomGap
        case .toolbarRow: 0
        case .stepper: PalMetrics.stepperHeaderBottomGap
        }
    }

    public var rowHeight: CGFloat? { self == .toolbarRow ? PalMetrics.sheetCloseControlSize : nil }

    #if os(macOS)
    private static let toolbarRowTopPadding = (MacLayoutMetrics.toolbarHeight - PalMetrics.sheetCloseControlSize) / 2
    #else
    private static let toolbarRowTopPadding: CGFloat = 0
    #endif
    public var titleFollowsLeadingButton: Bool { self != .standard }
    public var trailingFollowsTitle: Bool { self != .standard }
}

public enum SheetSurface: Sendable {
    case grouped
    case canvas
}

public struct SheetChrome<Trailing: View, Content: View>: View {
    public let title: String?
    public let leading: SheetLeadingButton
    public let titleAlignment: SheetTitleAlignment
    public let surface: SheetSurface
    public let headerStyle: SheetHeaderStyle
    public let escapes: Bool
    public let accessibilityIdentifier: String
    public let leadingAccessibilityIdentifier: String?
    public let leadingText: String?
    public let onLeading: () -> Void
    private let trailing: Trailing
    private let content: Content

    @Environment(\.hermesTheme) private var theme

    public init(
        title: String? = nil,
        leading: SheetLeadingButton = .close,
        titleAlignment: SheetTitleAlignment = .centered,
        surface: SheetSurface = .grouped,
        headerStyle: SheetHeaderStyle = .standard,
        escapes: Bool = true,
        accessibilityIdentifier: String,
        leadingAccessibilityIdentifier: String? = nil,
        leadingText: String? = nil,
        onLeading: @escaping () -> Void,
        @ViewBuilder trailing: () -> Trailing,
        @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.leading = leading
        self.titleAlignment = titleAlignment
        self.surface = surface
        self.headerStyle = headerStyle
        self.escapes = escapes
        self.accessibilityIdentifier = accessibilityIdentifier
        self.leadingAccessibilityIdentifier = leadingAccessibilityIdentifier
        self.leadingText = leadingText
        self.onLeading = onLeading
        self.trailing = trailing()
        self.content = content()
    }

    private var background: Color {
        Color(surface == .grouped ? theme.palette.sheetBackground : theme.palette.canvas)
    }

    @Environment(\.sheetChromeHostedInNavigation) private var hostedInNavigation

    public var body: some View {
        #if os(iOS)
        if hostedInNavigation {
            navigationContent
        } else {
            NavigationStack { navigationContent }
        }
        #else
        VStack(spacing: 0) {
            header
            content.safeAreaPadding(.bottom, PalMetrics.sheetBottomInset)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(background.ignoresSafeArea())
        .presentationBackground(background)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(accessibilityIdentifier)
        #endif
    }

    #if os(iOS)
    private var navigationContent: some View {
        AnyView(content)
            .palSoftScrollEdge(for: .top)
            .environment(\.sheetChromeHostedInNavigation, false)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .palScreenBackground(background)
            .navigationTitle(title ?? "")
            .navigationBarTitleDisplayMode(.inline)
            .navigationBarBackButtonHidden(leading != .back || leadingText != nil)
            .background { if leading == .back, leadingText != nil { SwipeBackEnabler() } }
            .toolbar {
                if let leadingText {
                    ToolbarItem(placement: .topBarLeading) {
                        SheetTextButton(
                            leadingText, leading: leading, escapes: false,
                            accessibilityIdentifier: leadingAccessibilityIdentifier ?? "\(accessibilityIdentifier)-\(leading.identifierSuffix)",
                            action: onLeading
                        )
                    }
                    .sharedBackgroundVisibility(.hidden)
                } else if leading == .close {
                    ToolbarItem(placement: .topBarLeading) {
                        SheetCloseButton(
                            accessibilityIdentifier: leadingAccessibilityIdentifier ?? "\(accessibilityIdentifier)-close", action: onLeading
                        )
                    }
                }
                if leadingText == nil, leading == .done {
                    ToolbarItem(placement: .topBarTrailing) {
                        SheetCloseButton(
                            accessibilityIdentifier: leadingAccessibilityIdentifier ?? "\(accessibilityIdentifier)-close", role: .confirm,
                            action: onLeading
                        )
                    }
                }
                if Trailing.self != EmptyView.self {
                    ToolbarItem(placement: .topBarTrailing) { trailing }
                }
            }
            .presentationBackground(background)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier(accessibilityIdentifier)
    }
    #endif

    private var inlineTitle: Bool { titleAlignment == .afterLeadingButton || headerStyle.titleFollowsLeadingButton }

    private var header: some View {
        ZStack {
            if let title, !inlineTitle {
                titleText(title)
            }
            HStack(spacing: 0) {
                leadingButton
                if let title, inlineTitle {
                    titleText(title).padding(.leading, 16)
                }
                if headerStyle.trailingFollowsTitle {
                    trailing.padding(.leading, 12)
                    Spacer(minLength: 0)
                } else {
                    Spacer(minLength: 0)
                    trailing
                }
            }
        }
        .frame(height: headerStyle.rowHeight)
        .padding(.horizontal, PalMetrics.sheetHeaderHorizontalPadding)
        .padding(.top, headerStyle.topPadding)
        .padding(.bottom, headerStyle.bottomGap)
    }

    @ViewBuilder
    private var leadingButton: some View {
        let identifier = leadingAccessibilityIdentifier ?? "\(accessibilityIdentifier)-\(leading.identifierSuffix)"
        if let leadingText {
            SheetTextButton(leadingText, leading: leading, escapes: escapes, accessibilityIdentifier: identifier, action: onLeading)
        } else {
            SheetGlassButton(leading: leading, escapes: escapes, accessibilityIdentifier: identifier, action: onLeading)
        }
    }

    private func titleText(_ title: String) -> some View {
        Text(title)
            .hermesText(.sheetTitle)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .lineLimit(1)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("\(accessibilityIdentifier)-title")
    }
}

extension SheetChrome where Trailing == EmptyView {
    public init(
        title: String? = nil,
        leading: SheetLeadingButton = .close,
        titleAlignment: SheetTitleAlignment = .centered,
        surface: SheetSurface = .grouped,
        headerStyle: SheetHeaderStyle = .standard,
        escapes: Bool = true,
        accessibilityIdentifier: String,
        leadingAccessibilityIdentifier: String? = nil,
        leadingText: String? = nil,
        onLeading: @escaping () -> Void,
        @ViewBuilder content: () -> Content
    ) {
        self.init(
            title: title,
            leading: leading,
            titleAlignment: titleAlignment,
            surface: surface,
            headerStyle: headerStyle,
            escapes: escapes,
            accessibilityIdentifier: accessibilityIdentifier,
            leadingAccessibilityIdentifier: leadingAccessibilityIdentifier,
            leadingText: leadingText,
            onLeading: onLeading,
            trailing: { EmptyView() },
            content: content
        )
    }
}

extension EnvironmentValues {
    @Entry public var sheetChromeHostedInNavigation = false
}
