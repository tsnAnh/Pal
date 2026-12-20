import PalDesign
import SwiftUI

enum MessageMenuMetrics {
    static let rowHeight: CGFloat = PlatformVariant.pick(mac: 30, iOS: 44)
    static let cellWidth: CGFloat = PlatformVariant.pick(mac: 32, iOS: 42)
    static let emojiFont: Font = .title2
    static let glyphFont: Font = .ramp(iOS: .subheadline, mac: .callout)
    static let glyphWidth: CGFloat = PlatformVariant.pick(mac: 16, iOS: 22)
    static let textFont: Font = .body
}

struct MessageMenuRow: View {
    let title: String
    let symbol: String
    let identifier: String
    let action: () -> Void

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                PalIcon(symbol, ink: .secondary)
                    .font(MessageMenuMetrics.glyphFont)
                    .frame(width: MessageMenuMetrics.glyphWidth)
                Text(title)
                    .font(MessageMenuMetrics.textFont)
                    .foregroundStyle(PalTokens.textPrimary)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 8)
            .frame(minHeight: MessageMenuMetrics.rowHeight)
            .background(hovering ? PalTokens.hover : Color.clear, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .macOnly { $0.onHover { hovering = $0 } }
        .accessibilityLabel(Text(title))
        .accessibilityIdentifier(identifier)
    }
}

#if os(iOS)
enum MessageSheetPage {
    case reactions
    case selectText
}

struct MessageMenuRequest: Identifiable {
    let id = UUID()
    let actions: MessageActions
    let page: MessageSheetPage
}

private struct MessageMenuPresenterKey: EnvironmentKey {
    static let defaultValue: (@MainActor (MessageMenuRequest) -> Void)? = nil
}

extension EnvironmentValues {
    var presentMessageMenu: (@MainActor (MessageMenuRequest) -> Void)? {
        get { self[MessageMenuPresenterKey.self] }
        set { self[MessageMenuPresenterKey.self] = newValue }
    }
}

private struct MessageMenuPresenter: ViewModifier {
    @State private var request: MessageMenuRequest?

    func body(content: Content) -> some View {
        content
            .environment(\.presentMessageMenu) { request = $0 }
            .sheet(item: $request) { current in
                MessageSheet(actions: current.actions, page: current.page) { request = nil }
            }
    }
}
#endif

extension View {
    func messageMenuPresenter() -> some View {
        #if os(iOS)
        modifier(MessageMenuPresenter())
        #else
        self
        #endif
    }
}
