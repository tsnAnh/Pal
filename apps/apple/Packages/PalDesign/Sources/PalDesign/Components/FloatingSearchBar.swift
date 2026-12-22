import SwiftUI

public struct FloatingSearchBarButton {
    public let systemName: String
    public let accessibilityLabel: String
    public let accessibilityIdentifier: String
    public let action: () -> Void

    public init(systemName: String, accessibilityLabel: String, accessibilityIdentifier: String, action: @escaping () -> Void) {
        self.systemName = systemName
        self.accessibilityLabel = accessibilityLabel
        self.accessibilityIdentifier = accessibilityIdentifier
        self.action = action
    }
}

public struct FloatingSearchBar: View {
    @Binding public var text: String
    public let prompt: String
    public let accessibilityLabel: String
    public let accessibilityIdentifier: String
    public let autoFocus: Bool

    @Environment(\.hermesTheme) private var theme
    @Environment(\.floatingBarMargins) private var barMargins
    @FocusState private var isFocused: Bool

    public init(
        text: Binding<String>,
        prompt: String = "Search",
        accessibilityLabel: String,
        accessibilityIdentifier: String,
        autoFocus: Bool = false
    ) {
        _text = text
        self.prompt = prompt
        self.accessibilityLabel = accessibilityLabel
        self.accessibilityIdentifier = accessibilityIdentifier
        self.autoFocus = autoFocus
    }

    private var hasText: Bool { !text.isEmpty }

    public var body: some View {
        PalGlassContainer(spacing: PalMetrics.searchBarButtonGap) {
            HStack(spacing: PalMetrics.searchBarButtonGap) {
                field
                if hasText {
                    glassCircle(
                        systemName: "xmark",
                        label: "Clear search",
                        identifier: "\(accessibilityIdentifier)-clear"
                    ) {
                        text = ""
                        isFocused = false
                    }
                }
            }
        }
        .padding(.horizontal, barMargins?.edge ?? PalMetrics.searchBarHorizontalMargin)
        .padding(.top, 8)
        .padding(.bottom, barMargins?.bottom ?? PalMetrics.searchBarBottomPadding)
        .animation(.snappy(duration: 0.2), value: hasText)
        .task {
            guard autoFocus else { return }
            try? await Task.sleep(for: .milliseconds(150))
            isFocused = true
        }
    }

    private var field: some View {
        HStack(spacing: 10) {
            PalIcon("magnifyingglass")
                .font(.ramp(iOS: .title3, mac: .title2))
                .accessibilityHidden(true)
            PalTextField(accessibilityLabel, text: $text, prompt: Text(prompt))
                .hermesText(.searchPrompt)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .searchFieldTraits()
                .focused($isFocused)
                .accessibilityIdentifier(accessibilityIdentifier)
        }
        .padding(.horizontal, 18)
        .frame(maxWidth: .infinity, minHeight: PalMetrics.searchBarHeight, maxHeight: PalMetrics.searchBarHeight)
        .palGlass(Capsule(), interactive: isFocused)
    }

    private func glassCircle(systemName: String, label: String, identifier: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            PalIcon(systemName)
                .font(.ramp(iOS: .title3, mac: .title2))
                .frame(width: PalMetrics.searchBarHeight, height: PalMetrics.searchBarHeight)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .palGlass(Circle())
        .accessibilityLabel(Text(label))
        .accessibilityIdentifier(identifier)
    }
}

extension View {
    fileprivate func searchFieldTraits() -> some View {
        #if os(iOS)
        textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .submitLabel(.search)
        #else
        autocorrectionDisabled()
        #endif
    }
}

public struct FloatingSearchLauncher: View {
    public let prompt: String
    public let accessibilityLabel: String
    public let accessibilityIdentifier: String
    public let trailingButton: FloatingSearchBarButton?
    public let action: () -> Void

    @Environment(\.hermesTheme) private var theme
    @ScaledMetric(relativeTo: .body) private var promptLine = PalMetrics.searchBarPromptLine
    @Environment(\.floatingBarMargins) private var barMargins

    private var height: CGFloat { max(PalMetrics.searchBarHeight, promptLine + PalMetrics.searchBarPromptPadding) }

    public init(
        prompt: String = "Search",
        accessibilityLabel: String,
        accessibilityIdentifier: String,
        trailingButton: FloatingSearchBarButton? = nil,
        action: @escaping () -> Void
    ) {
        self.prompt = prompt
        self.accessibilityLabel = accessibilityLabel
        self.accessibilityIdentifier = accessibilityIdentifier
        self.trailingButton = trailingButton
        self.action = action
    }

    public var body: some View {
        PalGlassContainer(spacing: PalMetrics.searchBarButtonGap) {
            HStack(spacing: PalMetrics.searchBarButtonGap) {
                Button(action: action) {
                    HStack(spacing: 8) {
                        PalIcon("magnifyingglass")
                            .font(.ramp(iOS: .body, mac: .title2))
                        Text(prompt)
                            .hermesText(.searchPrompt)
                            .foregroundStyle(Color(theme.palette.textSecondary))
                            .lineLimit(1)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .padding(.horizontal, PalMetrics.screenMargin)
                    .frame(maxWidth: .infinity, minHeight: height, maxHeight: height)
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .palGlass(Capsule())
                .accessibilityLabel(Text(accessibilityLabel))
                .accessibilityIdentifier(accessibilityIdentifier)
                if let trailingButton {
                    Button(action: trailingButton.action) {
                        PalIcon(trailingButton.systemName)
                            .font(.ramp(iOS: .title3, mac: .title2))
                            .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
                            .frame(width: height, height: height)
                            .contentShape(Circle())
                    }
                    .buttonStyle(.plain)
                    .palGlass(Circle())
                    .accessibilityLabel(Text(trailingButton.accessibilityLabel))
                    .accessibilityIdentifier(trailingButton.accessibilityIdentifier)
                    .accessibilityShowsLargeContentViewer()
                }
            }
        }
        .padding(.horizontal, barMargins?.edge ?? PalMetrics.searchBarHorizontalMargin)
        .padding(.top, 8)
        .padding(.bottom, barMargins?.bottom ?? PalMetrics.searchBarBottomPadding)
    }
}
