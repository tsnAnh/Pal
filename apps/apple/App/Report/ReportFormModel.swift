import Foundation
import Observation
import PalReport

@MainActor
@Observable
final class ReportFormModel: Identifiable, Equatable {
    enum Phase: Equatable {
        case editing
        case sending
        case queuedOffline
        case failed(String)
        case sent(Int)
    }

    let id = UUID()
    let problem: ReportProblemKey?
    let chatScope: String?
    var includeScreenshot = true
    var includeChat = false {
        didSet { if includeChat != oldValue { refreshScreenshot() } }
    }
    var sentence = "" {
        didSet { if sentence.unicodeScalars.count > ReportLimits.sentenceScalars { sentence = Self.capped(sentence) } }
    }

    private(set) var phase = Phase.editing
    private(set) var preview: ReportPreview?
    private(set) var screenshot: Data?
    private(set) var reportKey: String?
    let startedWithCapture: Bool
    private var capture: ReportScreenCapture?

    @ObservationIgnored private let center: ReportCenter
    @ObservationIgnored private var maskTask: Task<Void, Never>?

    init(center: ReportCenter, capture: ReportScreenCapture?, chatScope: String?, problem: ReportProblemKey?) {
        self.center = center
        self.capture = capture
        self.startedWithCapture = capture != nil
        self.chatScope = chatScope
        self.problem = problem
        refreshScreenshot()
        Task { await loadPreview() }
    }

    nonisolated static func == (lhs: ReportFormModel, rhs: ReportFormModel) -> Bool { lhs === rhs }

    var hasCapture: Bool { capture != nil }

    func loadPreview() async {
        let snapshot = center.environment.snapshot
        preview = await Task.detached {
            let recorded = snapshot()
            return ReportPreview.make(from: recorded, bytes: (try? recorded.encoded().count) ?? 0)
        }.value
    }

    func settleScreenshot() async {
        await maskTask?.value
    }

    func send() async {
        guard phase == .editing, let context = center.makeContext() else { return }
        phase = .sending
        let draft = ReportDraft(sentence: sentence, includeScreenshot: includeScreenshot, includeChat: includeChat, problem: problem, chatScope: chatScope)
        let capture = capture
        let snapshot = center.environment.snapshot
        let report = await Task.detached {
            let picture = draft.includeScreenshot ? capture?.maskedPNG(includeChat: draft.includeChat) : nil
            return try? ReportBuilder.make(draft: draft, snapshot: snapshot(), screenshot: picture, context: context)
        }.value
        guard let report else {
            phase = .failed("build")
            return
        }
        self.capture = nil
        reportKey = report.key
        phase = await center.submit(report)
        showTrackIfSent()
    }

    func retry() async {
        guard case .failed = phase else { return }
        guard let key = reportKey else {
            phase = .editing
            return
        }
        phase = .sending
        phase = await center.retryDelivery(key)
        showTrackIfSent()
    }

    private func showTrackIfSent() {
        guard case .sent = phase, let key = reportKey, center.activeForm === self else { return }
        center.showTrack(key)
    }

    func cancel() {
        dropCapture()
        if center.activeForm === self { center.sheet = nil }
    }

    func dropCapture() {
        maskTask?.cancel()
        capture = nil
        screenshot = nil
    }

    private func refreshScreenshot() {
        maskTask?.cancel()
        screenshot = nil
        guard let capture else { return }
        let chat = includeChat
        maskTask = Task { [weak self] in
            let masked = await Task.detached(priority: .userInitiated) { capture.maskedPNG(includeChat: chat) }.value
            guard !Task.isCancelled, let self, self.includeChat == chat else { return }
            self.screenshot = masked
        }
    }

    private static func capped(_ text: String) -> String {
        var total = 0
        var result = ""
        for character in text {
            total += character.unicodeScalars.count
            guard total <= ReportLimits.sentenceScalars else { break }
            result.append(character)
        }
        return result
    }
}
