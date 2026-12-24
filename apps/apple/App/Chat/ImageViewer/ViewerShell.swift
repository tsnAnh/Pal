#if os(macOS)
import PalChat
import PalDesign
import SwiftUI

struct ViewerShell<Content: View, Composer: View>: View {
    let title: String
    let actions: [ViewerAction]
    let disabled: Set<ViewerAction>
    let perform: (ViewerAction) -> Void
    let drag: (() -> NSItemProvider)?
    private let content: Content
    private let composer: Composer

    init(
        title: String,
        actions: [ViewerAction],
        disabled: Set<ViewerAction>,
        perform: @escaping (ViewerAction) -> Void,
        drag: (() -> NSItemProvider)? = nil,
        @ViewBuilder content: () -> Content,
        @ViewBuilder composer: () -> Composer
    ) {
        self.title = title
        self.actions = actions
        self.disabled = disabled
        self.perform = perform
        self.drag = drag
        self.content = content()
        self.composer = composer()
    }

    private var titleClearance: CGFloat { ViewerBarMetrics.titleClearance(actionCount: actions.count) }

    var body: some View {
        VStack(spacing: 0) {
            topBar
            content.frame(maxWidth: .infinity, maxHeight: .infinity)
            composer.padding(.bottom, 4)
        }
        .reportMasked()
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(PalTokens.content.ignoresSafeArea())
        .contentShape(Rectangle())
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityIdentifier("imageViewer")
    }

    private var topBar: some View {
        ZStack {
            Text(title)
                .font(.headline)
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
                .padding(.horizontal, 16)
                .padding(.vertical, 6)
                .palClearGlass(Capsule(), interactive: false)
                .modifier(OptionalDrag(provider: drag))
                .padding(.horizontal, titleClearance)
                .accessibilityIdentifier("imageViewerTitle")
            HStack {
                Spacer(minLength: 0)
                PalGlassContainer(spacing: 8) {
                    HStack(spacing: 8) {
                        ForEach(actions, id: \.self) { action in
                            actionButton(action)
                                .disabled(disabled.contains(action))
                                .opacity(disabled.contains(action) ? 0.35 : 1)
                        }
                    }
                }
            }
            .padding(.trailing, ViewerBarMetrics.margin)
        }
        .frame(height: 56)
    }

    @ViewBuilder
    private func actionButton(_ action: ViewerAction) -> some View {
        switch action {
        case .edit:
            PalClearGlassIconButton(systemName: "pencil", label: action.label, identifier: action.identifier) { perform(action) }
        case .share:
            PalClearGlassIconButton(systemName: "square.and.arrow.up", label: action.label, identifier: action.identifier) { perform(action) }
        case .copy:
            PalClearGlassIconButton(systemName: "doc.on.doc", label: action.label, identifier: action.identifier) { perform(action) }
        case .download:
            PalClearGlassIconButton(systemName: "arrow.down.to.line", label: action.label, identifier: action.identifier) { perform(action) }
                .keyboardShortcut("s", modifiers: .command)
        case .openInBrowser:
            PalClearGlassIconButton(systemName: "arrow.up.right.square", label: action.label, identifier: action.identifier) { perform(action) }
        case .close:
            SheetGlassButton(clear: true, escapes: false, accessibilityIdentifier: action.identifier) { perform(action) }
        }
    }
}

private enum ViewerBarMetrics {
    static let margin: CGFloat = 14
    private static let minimumTitleClearance: CGFloat = 148
    private static let buttonSize: CGFloat = 32
    private static let buttonGap: CGFloat = 8
    private static let air: CGFloat = 12

    static func titleClearance(actionCount: Int) -> CGFloat {
        max(minimumTitleClearance, margin + CGFloat(actionCount) * (buttonSize + buttonGap) + air)
    }
}

private struct OptionalDrag: ViewModifier {
    let provider: (() -> NSItemProvider)?

    func body(content: Content) -> some View {
        if let provider {
            content.onDrag(provider)
        } else {
            content
        }
    }
}

extension ViewerAction {
    var identifier: String {
        switch self {
        case .edit: "imageViewerEdit"
        case .share: "imageViewerShare"
        case .copy: "imageViewerCopy"
        case .download: "imageViewerDownload"
        case .openInBrowser: "imageViewerOpenInBrowser"
        case .close: "imageViewerClose"
        }
    }
}
#endif
