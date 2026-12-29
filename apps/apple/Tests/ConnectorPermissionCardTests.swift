import Foundation
import PalProtocol
import SwiftUI
import Testing

@testable import Pal
@testable import PalChat

@MainActor
@Suite("Permission card")
struct ConnectorPermissionCardTests {
    private static let morning: Double = 1_800_000_000

    private func payload(
        connected: Bool = true, waiting: [JSONValue]? = nil, reason: String = "Needs the release notes.", app: String = "Notion",
        capabilities: [String] = ["Read pages", "Write pages", "Search", "Comment"]
    ) -> JSONValue {
        [
            "kind": "form", "prompt_id": "cr-0123456789abcdef", "execution_generation": 0, "form_kind": "permission",
            "title": .string("Juno wants to use \(app)"), "purpose": .string(reason), "service": "notion",
            "service_name": .string(app), "fields": [], "connected": .bool(connected),
            "capabilities": .array(capabilities.map { .string($0) }), "created_at": .double(Self.morning),
            "waiting": .array(waiting ?? [["origin": "chat", "name": .null, "since": .double(Self.morning)]]),
        ]
    }

    private func frame(_ type: String, _ payload: JSONValue, seq: Int) -> SessionEventFrame {
        SessionEventFrame(event: SessionEvent(type: type, payload: payload), sessionID: "s1", seq: seq, replayEpoch: "e1")
    }

    private func transcript(_ request: JSONValue, settled: String? = nil) throws -> SecureFormCard {
        var transcript = Transcript()
        let snapshot: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0]
        _ = transcript.reconcile(with: try snapshot.decoded(as: SessionSnapshot.self))
        _ = transcript.apply(frame("form.request", request, seq: 1))
        if let settled {
            let event: JSONValue = ["prompt_id": "cr-0123456789abcdef", "execution_generation": 0, "status": .string(settled)]
            _ = transcript.apply(frame("form.settled", event, seq: 2))
        }
        let cards = transcript.items.compactMap { item -> SecureFormCard? in
            if case .secureForm(let card) = item.content { card } else { nil }
        }
        return try #require(cards.first)
    }

    private func wording(_ request: JSONValue, now: Date = Date(timeIntervalSince1970: morning)) throws -> PermissionCardWording {
        PermissionCardWording(request: try transcript(request).request, bot: "Juno", now: now)
    }

    @Test func askNamesTheBotTheAppItsReasonAndAtMostThreeThingsItAllows() throws {
        let card = try wording(payload())
        #expect(card.kicker == "Permission to use an app")
        #expect(card.title == "Let Juno use Notion?")
        #expect(card.reason == "Needs the release notes.")
        #expect(card.lines == ["Read pages", "Write pages", "Search"])
        #expect(card.allowTitle == "Allow")
        #expect(try transcript(payload()).request.expiresAt == nil)
    }

    @Test func anAppThatIsNotConnectedOffersToConnectIt() throws {
        let card = try wording(payload(connected: false))
        #expect(card.title == "Connect Notion for Juno?")
        #expect(card.reason == "Needs the release notes. Notion isn’t connected to Pal yet.")
        #expect(card.allowTitle == "Connect")
    }

    @Test func aScheduledJobWaitingWhileAwaySaysSinceWhenAndNamesTheJob() throws {
        let waiting: [JSONValue] = [
            ["origin": "chat", "name": .null, "since": .double(Self.morning - 7200)],
            ["origin": "cron", "name": "Morning report", "since": .double(Self.morning)],
        ]
        let since = Date(timeIntervalSince1970: Self.morning)
        let card = try wording(payload(waiting: waiting), now: since.addingTimeInterval(60))
        #expect(card.kicker == "Permission to use an app · waiting since \(ChatTimestampCache.shared.label(for: since, style: .clock))")
        #expect(card.reason == "Scheduled job “Morning report”: Needs the release notes.")
        let later = try wording(payload(waiting: waiting), now: since.addingTimeInterval(3 * 86_400))
        #expect(later.kicker == "Permission to use an app · waiting since \(ChatTimestampCache.shared.label(for: since))")
    }

    @Test func allowedAndDeniedLeaveARecordThatSaysWhatTheBotCanDo() throws {
        let allowed = try #require(try transcript(payload(), settled: "allowed").record)
        #expect(SecureFormWording.recordTitle(allowed, bot: "Juno") == "Juno can use Notion")
        #expect(allowed.service == "notion")
        #expect(allowed.time != nil)
        let denied = try #require(try transcript(payload(), settled: "denied").record)
        #expect(SecureFormWording.recordTitle(denied, bot: "Juno") == "You denied Notion")
        #expect(SecureFormWording.recordSubtitle(denied, bot: "Juno") == "Juno can’t use Notion yet.")
    }

    @Test func anAnswerGivenTodayIsStampedWithItsTimeAlone() {
        let now = Date(timeIntervalSince1970: Self.morning)
        #expect(SecureFormRecordCard.timeStyle(.permission, at: now, now: now) == .clock)
        #expect(SecureFormRecordCard.timeStyle(.permission, at: now.addingTimeInterval(-3 * 86_400), now: now) == .separator)
        #expect(SecureFormRecordCard.timeStyle(.secret, at: now, now: now) == .separator)
    }

    @Test func aNotConnectedAnswerKeepsTheCardAndARepeatTapWhileSendingDoesNothing() throws {
        let form = SecureFormModel(request: try transcript(payload(connected: false)).request)
        #expect(form.beginDecision())
        #expect(!form.beginDecision())
        form.finishDecision(.notConnected)
        #expect(form.phase == .editing)
        #expect(form.beginDecision())
        form.decisionThrew()
        #expect(form.phase.acceptsInput)
        #expect(form.beginDecision())
        form.finishDecision(.alreadyResolved)
        #expect(form.phase == .resolvedElsewhere)
    }

    private func size(_ request: JSONValue, bot: String, typeSize: DynamicTypeSize = .large) throws -> CGSize {
        let decoded = try transcript(request).request
        let card = SecureFormPermissionCard(
            wording: PermissionCardWording(request: decoded, bot: bot), service: decoded.service,
            appName: decoded.serviceName ?? "", phase: .editing, notice: nil, deny: {}, allow: {}
        )
        .environment(\.dynamicTypeSize, typeSize)
        let proposal = CGSize(width: 320, height: 10_000)
        #if os(macOS)
        return NSHostingController(rootView: card).sizeThatFits(in: proposal)
        #else
        return UIHostingController(rootView: card).sizeThatFits(in: proposal)
        #endif
    }

    @Test(arguments: [DynamicTypeSize.large, .accessibility3])
    func longNamesAndReasonsWrapInsideANarrowCard(typeSize: DynamicTypeSize) throws {
        let short = try size(payload(), bot: "Juno", typeSize: typeSize)
        let long = try size(
            payload(
                reason: String(repeating: "Compare the store numbers with last week. ", count: 6),
                app: "Internal Analytics Warehouse Console"
            ),
            bot: "Internal App Intelligence Data Warehouse", typeSize: typeSize
        )
        #expect(long.width <= 321)
        #expect(long.height > short.height + 60)
    }
}
