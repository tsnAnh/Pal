import PalChat
import PalDesign
import PalDiagnostics
import PalProtocol
import SwiftUI

struct ChatRowView: View {
    let row: ChatRow
    let context: ChatRowContext
    let model: ChatModel
    let openModelProviders: () -> Void
    let openThread: (BotThreadLink) -> Void

    @Environment(\.hermesTheme) private var theme

    private var findQuery: String { context.findQuery }
    private var isCurrentMatch: Bool { context.isCurrentMatch }

    private var leadingGap: CGFloat {
        switch row.run.gap {
        case .none: 0
        case .sameSender: ChatMetrics.sameSenderGap
        case .senderSwitch: ChatMetrics.senderSwitchGap
        }
    }

    var body: some View {
        let _ = PalPerf.event("chat.row.body") // swiftlint:disable:this redundant_discardable_let
        VStack(alignment: .leading, spacing: 0) {
            if row.showsUnreadDivider {
                UnreadDivider(label: String(localized: "New"), ink: BubblePalette.ink(accent: context.accent))
                    .accessibilityIdentifier("unreadDivider")
            }
            if let separator = row.separator {
                timeSeparator(separator)
                    .accessibilityIdentifier("timeSeparator")
            }
            content
        }
        .padding(.top, leadingGap)
        .environment(\.chatImageOpener) { reference in model.openImage(reference, inRow: row.id) }
        .environment(\.chatFileOpener) { file in model.openFile(file) }
        .environment(\.chatDocumentOpener) { file, zoom in model.openFile(file, zoom: zoom) }
        .environment(\.mediaRowID, row.id)
    }

    private func timeSeparator(_ date: Date) -> some View {
        ChatTimeSeparator(text: ChatTimestampCache.shared.label(for: date), followsUnreadDivider: row.showsUnreadDivider)
    }

    @ViewBuilder
    private var content: some View {
        switch row.kind {
        case .user(let text, let delivery):
            let actions = userActions(text: text, delivery: delivery)
            UserBubble(
                text: text, images: row.images, files: row.files, delivery: delivery,
                highlight: findQuery, isCurrentMatch: isCurrentMatch
            ) { id in
                model.retry(id)
            }
            .environment(\.messageActions, actions)
            .environment(\.chatImageLoader, model.imageLoader)
            .environment(\.chatFileActions, model.fileActions)
            .rowHoverWiring(actions)
        case .assistant(let parsed):
            let actions = messageActions(for: parsed.source, tables: { parsed.document.tables })
            if let speaker = context.speaker, case .head = row.run.role {
                ChatRunHeader(speaker: speaker, sentAt: row.sentAt)
            }
            AssistantBubble(
                text: parsed.source, parsed: parsed, images: row.images, files: row.files, filesPending: row.isStreaming,
                highlight: findQuery, isCurrentMatch: isCurrentMatch, isStreaming: row.isStreaming, wholeBubbleSelection: !row.isStreaming
            )
                .environment(\.messageActions, actions)
                .environment(\.chatImageLoader, model.imageLoader)
                .environment(\.chatFileActions, model.fileActions)
                .rowHoverWiring(actions)
        case .clarifyAnswered, .clarify:
            ClarifyRowContent(kind: row.kind, accent: context.accent, model: model)
        case .secureForm(let card):
            SecureFormRowContent(card: card, model: model)
        case .connection(let card):
            ConnectionRequestCard(card: card, answering: context.answeringConnections) { target, decision in
                model.answerConnection(opID: card.operation.opID, target: target.name, decision: decision)
            }
        case .noProvider:
            NoProviderCard(connect: openModelProviders)
        case .notice(let notice):
            NoticeRow(notice: notice, avatars: model.avatars, highlight: findQuery, isCurrentMatch: isCurrentMatch)
        case .botThread(let link):
            BotThreadLinkRow(link: link, avatars: model.avatars) { openThread(link) }
                .zoomSource(.thread(id: link.threadID, rowID: row.id))
        case .imageGeneration(let generation):
            GeneratedImageRow(generation: generation)
                .environment(\.chatImageLoader, model.imageLoader)
        case .routineOffer(let card):
            RoutineOfferRow(card: card, model: model)
        }
    }
}

private extension View {
    func rowHoverWiring(_ actions: MessageActions?) -> some View {
        #if os(macOS)
        macRowHover(actions: actions)
        #else
        self
        #endif
    }
}

extension ChatRowView: @preconcurrency Equatable {
    static func == (lhs: ChatRowView, rhs: ChatRowView) -> Bool {
        lhs.row == rhs.row && lhs.context == rhs.context
    }
}

struct UserBubble: View {
    let text: String
    var images: [ImageReference] = []
    var files: [FileReference] = []
    let delivery: BubbleDelivery
    let highlight: String
    let isCurrentMatch: Bool
    let retry: (String) -> Void

    @Environment(\.hermesTheme) private var theme

    private var paint: (foreground: Color, background: Color) { (PalTokens.textPrimary, PalTokens.agentBubble) }

    var body: some View {
        let message = UserMessageParts.cached(text)
        VStack(alignment: .trailing, spacing: 4) {
            if !images.isEmpty {
                HStack(spacing: 0) {
                    Spacer(minLength: 0)
                    ChatImageGrid(images: images)
                }
                .bubbleWidth(.trailing)
            }
            let media = MediaReference.split(files).media
            if !media.isEmpty {
                HStack(spacing: 0) {
                    Spacer(minLength: 0)
                    MediaGrid(media: media)
                }
                .bubbleWidth(.trailing)
            }
            if message.quote != nil || !message.body.isEmpty {
                HStack(spacing: 0) {
                    Spacer(minLength: 0)
                    ChatBubble(fill: paint.background) {
                        VStack(alignment: .leading, spacing: 6) {
                            if let quote = message.quote {
                                UserQuoteBlock(text: quote, foreground: paint.foreground)
                            }
                            if !message.body.isEmpty {
                                UserBodyText(parts: message, highlight: highlight, isCurrentMatch: isCurrentMatch, foreground: paint.foreground)
                            }
                        }
                        .bubbleTextSelection()
                    }
                    .bubbleAccessibility(text: message.spoken, identifier: "userBubble")
                    .messageActions(side: .user)
                }
                .bubbleWidth(.trailing)
            }
            failedStatus
        }
        .chatRowFrame(for: .user)
    }

    @ViewBuilder
    private var failedStatus: some View {
        switch delivery {
        case .sent, .sending:
            EmptyView()
        case .failed(let id):
            Button { retry(id) } label: {
                Label("Not sent. Tap to retry", palIcon: "exclamationmark.circle.fill", ink: .destructive)
                    .font(.caption)
                    .foregroundStyle(Color(theme.palette.destructive))
            }
            .accessibilityIdentifier("deliveryFailed")
        }
    }
}

struct NoticeRow: View {
    let notice: ChatNotice
    let avatars: ParticipantAvatars
    let highlight: String
    let isCurrentMatch: Bool

    @Environment(\.hermesTheme) private var theme
    @Environment(\.chatAccent) private var chatAccent

    private var sender: BotThreadParticipant {
        switch notice {
        case .botMessage(let sender, _): Self.participant(sender)
        case .botExchange(let exchange): Self.participant(exchange.sender)
        }
    }

    private var prefix: String {
        switch notice {
        case .botMessage: BotThreadChip.prefix(kind: .messageFrom, count: 1)
        case .botExchange(let exchange): BotThreadChip.prefix(kind: exchange.kind, count: exchange.count)
        }
    }

    private static func participant(_ sender: BotSender) -> BotThreadParticipant {
        BotThreadParticipant(key: sender.handle, isSelf: false, localProfile: sender.handle, displayName: sender.name, handle: sender.handle)
    }

    var body: some View {
        BotThreadChip(prefix: prefix, participant: sender, avatars: avatars)
            .foregroundStyle(highlightMark?.ink ?? Color(theme.palette.textSecondary))
            .padding(.vertical, 4)
            .padding(.horizontal, 10)
            .background(highlightMark?.fill ?? .clear, in: Capsule())
            .chatRowFrame(for: .system)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text("\(prefix) \(sender.displayName)"))
            .accessibilityIdentifier("inboundNotice")
    }

    private var highlightMark: FindMark? {
        guard !highlight.isEmpty, case .botMessage(let sender, let body) = notice,
              (sender.name + " " + body).range(of: highlight, options: [.caseInsensitive, .diacriticInsensitive]) != nil
        else { return nil }
        return FindMark(accent: chatAccent, isCurrent: isCurrentMatch)
    }
}

struct BotThreadChip: View {
    let prefix: String
    let participant: BotThreadParticipant
    let avatars: ParticipantAvatars

    static func prefix(kind: BotThreadLink.Kind, count: Int) -> String {
        if count > 1 { return String(localized: "\(count) messages with") }
        return kind == .messaged ? String(localized: "Message to") : String(localized: "Message from")
    }

    var body: some View {
        HStack(spacing: 7) {
            Text(prefix)
            BotAvatarView(spec: avatars.spec(for: participant), size: ChatMetrics.linkAvatarSize, animated: false)
            Text(participant.displayName).lineLimit(1)
        }
        .hermesText(.chip)
    }
}

struct BotThreadLinkRow: View {
    let link: BotThreadLink
    let avatars: ParticipantAvatars
    let open: () -> Void

    @Environment(\.hermesTheme) private var theme

    private var prefix: String { BotThreadChip.prefix(kind: link.kind, count: link.count) }

    var body: some View {
        Button(action: open) {
            BotThreadChip(prefix: prefix, participant: link.counterpart, avatars: avatars)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .padding(.vertical, 4)
                .chatRowFrame(for: .system)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("\(prefix) \(link.counterpart.displayName)"))
        .accessibilityAddTraits(.isButton)
        .accessibilityIdentifier("botThreadLink")
    }
}

struct UserMessageParts: Equatable {
    let quote: String?
    let body: String
    let mentions: [FileMention]
    let attributedBody: AttributedString
    let spoken: String

    nonisolated(unsafe) private static let cache: NSCache<NSString, UserMessagePartsBox> = {
        let cache = NSCache<NSString, UserMessagePartsBox>()
        cache.countLimit = 512
        return cache
    }()

    static func cached(_ text: String) -> UserMessageParts {
        let key = text as NSString
        if let hit = cache.object(forKey: key) { return hit.value }
        let parts = UserMessageParts(text)
        cache.setObject(UserMessagePartsBox(parts), forKey: key)
        return parts
    }

    init(_ text: String) {
        let (quote, body) = Self.split(text)
        self.quote = quote
        self.body = body
        mentions = FileMentions.find(in: body)
        attributedBody = FileMentionBody.attributed(body, mentions: mentions)
        spoken = [quote, body.isEmpty ? nil : FileMentionBody.spoken(body, mentions: mentions)].compactMap { $0 }.joined(separator: "\n")
    }

    private static func split(_ text: String) -> (quote: String?, body: String) {
        guard text.hasPrefix(">"), let split = text.range(of: "\n\n") else { return (nil, text) }
        let head = text[..<split.lowerBound]
        let lines = head.split(separator: "\n", omittingEmptySubsequences: false)
        guard lines.allSatisfy({ $0.hasPrefix(">") }) else { return (nil, text) }
        let quote = lines.map { $0.dropFirst().drop(while: { $0 == " " }) }.joined(separator: " ")
        return (quote, String(text[split.upperBound...]))
    }
}

private final class UserMessagePartsBox {
    let value: UserMessageParts

    init(_ value: UserMessageParts) {
        self.value = value
    }
}

struct UserQuoteBlock: View {
    let text: String
    let foreground: Color

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Capsule()
                .fill(foreground.opacity(0.55))
                .frame(width: 3) // chat-row-alignment: ok quote bar, not a row width
            Text(text)
                .hermesText(.chatBody)
                .foregroundStyle(foreground.opacity(0.72))
                .lineLimit(4)
                .fixedSize(horizontal: false, vertical: true)
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

enum ChatTimestamp {
    static func label(for date: Date, now: Date = Date(), calendar: Calendar = .current, bundle: Bundle = .main) -> String {
        let time = ClockTime.label(for: date)
        if calendar.isDate(date, inSameDayAs: now) { return String(localized: "Today \(time)", table: "DateWords", bundle: bundle) }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(date, inSameDayAs: yesterday) {
            return String(localized: "Yesterday \(time)", table: "DateWords", bundle: bundle)
        }
        if let weekAgo = calendar.date(byAdding: .day, value: -6, to: calendar.startOfDay(for: now)), date >= weekAgo {
            return "\(date.formatted(.dateTime.weekday(.wide))) \(time)"
        }
        return "\(date.formatted(.dateTime.month(.abbreviated).day())) \(time)"
    }
}

extension ChatRow {
    enum Sender {
        case user
        case assistant
    }

    var sender: Sender? {
        switch kind {
        case .user: .user
        case .assistant: .assistant
        default: nil
        }
    }
}

extension ChatRow.Sender {
    var surface: ChatMessageSurface {
        switch self {
        case .user: .bubble
        case .assistant: .page
        }
    }
}

extension View {
    func bubbleAccessibility(text: String, identifier: String) -> some View {
        accessibilityElement(children: .ignore).accessibilityLabel(Text(text)).accessibilityIdentifier(identifier)
    }

    func bubbleTextSelection() -> some View {
        macOnly { $0.textSelection(.enabled) }
    }
}
