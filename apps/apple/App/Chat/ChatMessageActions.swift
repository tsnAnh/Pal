import PalChat
import PalDesign
import SwiftUI

enum MessageSide {
    case assistant
    case user
}

enum MessageReactions {
    static let choices = ReactionCatalog.quick
}

struct MessageActions: Sendable {
    let rowID: String
    let text: String
    let reaction: String?
    let ink: Color
    let canReact: @MainActor @Sendable () -> Bool
    let react: @MainActor @Sendable (String) -> Void
    let reply: @MainActor @Sendable () -> Void
    let isChatUnread: @MainActor @Sendable () -> Bool
    let toggleUnread: @MainActor @Sendable () -> Void
    let retry: (@MainActor @Sendable () -> Void)?
    let tables: @MainActor @Sendable () -> [MarkdownTable]

    var isOwnFailed: Bool { retry != nil }

    @MainActor
    func plan(offersSelectText: Bool) -> MessageActionPlan {
        MessageActionPlan(
            isOwnFailed: isOwnFailed,
            hasTable: !tables().isEmpty,
            isChatUnread: isChatUnread(),
            offersSelectText: offersSelectText
        )
    }
}

private struct MessageActionsKey: EnvironmentKey {
    static let defaultValue: MessageActions? = nil
}

extension EnvironmentValues {
    var messageActions: MessageActions? {
        get { self[MessageActionsKey.self] }
        set { self[MessageActionsKey.self] = newValue }
    }
}

extension View {
    func messageActions(side: MessageSide, placement: MessageChromePlacement = .beside) -> some View {
        modifier(MessageActionsModifier(side: side, placement: placement))
    }
}

private struct MessageActionsModifier: ViewModifier {
    let side: MessageSide
    let placement: MessageChromePlacement

    @Environment(\.messageActions) private var actions

    func body(content: Content) -> some View {
        #if os(macOS)
        content.modifier(MacMessageActionsModifier(side: side, placement: placement, actions: actions))
        #else
        content
            .modifier(TouchMessageMenu(actions: actions))
            .overlay(alignment: side == .user ? .topLeading : .topTrailing) {
                if let reaction = actions?.reaction {
                    MessageReactionBadge(emoji: reaction)
                        .offset(badgeOffset)
                }
            }
            .modifier(TouchMessageSwipe(actions: actions))
        #endif
    }

    #if os(iOS)
    private var badgeOffset: CGSize {
        if placement == .insideBubble { return placement.badgeOffset }
        let outset = MessageChromePlacement.besideBadgeOutset
        return CGSize(width: side == .user ? -outset.width : outset.width, height: outset.height)
    }
    #endif
}

#if os(iOS)
private struct SwipeDrag {
    var tracking = false
    var offset: CGFloat = 0
    var buzzed = false
}

private struct SwipeReplyGlyph: View {
    let progress: CGFloat

    var body: some View {
        PalGlassContainer {
            PalIcon("arrow.uturn.left")
                .font(.subheadline.weight(.semibold))
                .frame(width: 32, height: 32)
                .palGlass(Circle(), interactive: false)
        }
        .padding(.leading, 8)
        .opacity(progress)
        .scaleEffect(0.6 + 0.4 * progress)
        .accessibilityHidden(true)
    }
}

private struct TouchMessageMenu: ViewModifier {
    let actions: MessageActions?

    @Environment(\.presentMessageMenu) private var presentMenu

    func body(content: Content) -> some View {
        if let actions {
            let present: @MainActor (MessageSheetPage) -> Void = { page in
                presentMenu?(MessageMenuRequest(actions: actions, page: page))
            }
            content
                .contentShape(.contextMenuPreview, ChatBubbleShape())
                .contextMenu { MessageContextMenu(actions: actions, present: present) }
                .accessibilityAction(named: Text("Reply")) { actions.reply() }
                .accessibilityAction(named: Text("Copy")) { Pasteboard.string = actions.text }
                .accessibilityAction(named: Text("React")) {
                    if actions.canReact() { present(.reactions) }
                }
        } else {
            content
        }
    }
}

private struct TouchMessageSwipe: ViewModifier {
    let actions: MessageActions?

    @State private var swipe = SwipeDrag()

    private var swipeGesture: ScrollSafePan {
        ScrollSafePan { start, velocity in
            actions?.isOwnFailed == false && SwipeReply.begins(startX: start.x, velocity: velocity)
        } update: { phase in
            switch phase {
            case .changed(let sample):
                swipe.tracking = true
                let offset = SwipeReply.offset(for: sample.translation.width)
                if swipe.offset != offset { swipe.offset = offset }
                if !swipe.buzzed, SwipeReply.reachedThreshold(sample.translation.width) {
                    swipe.buzzed = true
                    Haptics.light()
                }
            case .ended(let sample):
                withAnimation(.spring(response: 0.3, dampingFraction: 0.7)) { swipe = SwipeDrag() }
                if SwipeReply.reachedThreshold(sample.translation.width) { actions?.reply() }
            case .cancelled:
                withAnimation(.spring(response: 0.3, dampingFraction: 0.7)) { swipe = SwipeDrag() }
            }
        }
    }

    func body(content: Content) -> some View {
        if actions != nil {
            content
                .offset(x: swipe.offset)
                .background(alignment: .leading) {
                    if swipe.tracking {
                        SwipeReplyGlyph(progress: SwipeReply.progress(for: swipe.offset))
                            .transition(.opacity)
                    }
                }
                .gesture(swipeGesture)
        } else {
            content
        }
    }
}
#endif

struct MessageReactionBadge: View {
    let emoji: String

    var body: some View {
        Text(emoji)
            .font(.ramp(iOS: .footnote, mac: .body))
            .frame(width: 24, height: 24)
            .background(PalTokens.elevated, in: Circle())
            .overlay(Circle().strokeBorder(PalTokens.panelBorder, lineWidth: 1))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(emoji))
            .accessibilityIdentifier("messageReaction")
    }
}
