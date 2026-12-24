import Foundation
import Observation
import PalBlackBox
import PalReport

@MainActor
@Observable
final class ReportCenter {
    enum Sheet: Identifiable, Equatable {
        case form(ReportFormModel)
        case track(String)

        var id: String {
            switch self {
            case .form(let form): "form-\(form.id)"
            case .track(let key): "track-\(key)"
            }
        }
    }

    struct Pill: Equatable, Identifiable {
        let id = UUID()
        let thumbnail: Data?
    }

    enum Banner: Equatable {
        case screenshot(Pill)
        case crash
    }

    private struct Account {
        let hash: String
        let outbox: ReportOutbox
        let feed: Task<Void, Never>
    }

    static let crashSentence = "Pal quit unexpectedly."
    static let crashKey = ReportProblemKey(source: "app", method: "crash", reason: "quit_unexpectedly", code: nil)

    private(set) var reports: [StoredReport] = []
    private(set) var availability = ReportAccess.Verdict.unknown
    private(set) var banner: Banner?
    private(set) var dismissedFixed: Set<String> = []
    var updateStaged: @MainActor () -> Bool = { false }
    var restartToUpdate: @MainActor () -> Void = {}
    var sheet: Sheet? {
        didSet { sheetDidChange(from: oldValue) }
    }

    @ObservationIgnored let environment: ReportEnvironment
    @ObservationIgnored private var account: Account?
    @ObservationIgnored private var pillOrigin: (capture: ReportScreenCapture, chatScope: String?)?
    @ObservationIgnored private var bannerExpiry: Task<Void, Never>?
    @ObservationIgnored private var statusPoll: Task<Void, Never>?
    @ObservationIgnored let redelivery = ReportRedelivery()

    init(environment: ReportEnvironment) {
        self.environment = environment
        bindAccount()
    }

    var isAvailable: Bool { availability == .available }

    var activeForm: ReportFormModel? {
        if case .form(let form)? = sheet { form } else { nil }
    }

    var fixedReport: StoredReport? {
        reports.first { !dismissedFixed.contains($0.key) && progress(for: $0).fixedOnDevice }
    }

    func progress(for report: StoredReport) -> ReportProgress {
        ReportProgress.derive(from: report, runningBuild: environment.runningBuild(), updateStaged: updateStaged())
    }

    func refresh() async {
        bindAccount()
        guard account != nil else { return }
        if environment.isLive() { await refreshAvailability() }
        await deliver()
    }

    func reload() async {
        guard let outbox = account?.outbox else { return }
        let latest = await outbox.reports()
        guard account?.outbox === outbox else { return }
        reports = latest
        scheduleRedelivery()
    }

    func beginReport(problem: ReportProblemKey? = nil) {
        guard isAvailable, account != nil, activeForm == nil else { return }
        let capture = environment.capture()
        dismissBanner()
        sheet = .form(ReportFormModel(center: self, capture: capture, chatScope: environment.chatScope(), problem: problem))
    }

    func screenshotTaken() async {
        guard isAvailable, account != nil, let capture = environment.capture() else { return }
        let thumbnail = await Task.detached { capture.maskedPNG(includeChat: false) }.value
        guard isAvailable else { return }
        pillOrigin = (capture, environment.chatScope())
        show(.screenshot(Pill(thumbnail: thumbnail)))
    }

    func openPillReport() {
        guard isAvailable, case .screenshot? = banner, activeForm == nil else { return }
        let origin = pillOrigin
        dismissBanner()
        sheet = .form(ReportFormModel(center: self, capture: origin?.capture, chatScope: origin?.chatScope, problem: nil))
    }

    func dismissBanner() {
        bannerExpiry?.cancel()
        bannerExpiry = nil
        pillOrigin = nil
        banner = nil
    }

    func offerCrash() {
        guard isAvailable, account != nil else { return }
        show(.crash)
    }

    func skipCrash() {
        guard banner == .crash else { return }
        dismissBanner()
    }

    func sendCrashReport() async {
        guard isAvailable, banner == .crash else { return }
        dismissBanner()
        let snapshot = await environment.savedSnapshot() ?? environment.snapshot()
        let draft = ReportDraft(sentence: Self.crashSentence, includeScreenshot: false, includeChat: false, problem: Self.crashKey)
        guard let context = makeContext(),
              let report = try? await Task.detached(operation: {
                  try ReportBuilder.make(draft: draft, snapshot: snapshot, screenshot: nil, context: context)
              }).value
        else { return }
        _ = await submit(report)
    }

    func showTrack(_ key: String) {
        guard account != nil else { return }
        sheet = .track(key)
    }

    func dismissFixed() {
        guard let report = fixedReport, let hash = account?.hash else { return }
        dismissedFixed.insert(report.key)
        dismissedFixed.formIntersection(reports.map(\.key))
        environment.defaults.set(Array(dismissedFixed), forKey: Self.dismissedKey(hash))
    }

    func submit(_ report: OutgoingReport) async -> ReportFormModel.Phase {
        guard let outbox = account?.outbox else { return .failed("signed_out") }
        do {
            try await outbox.enqueue(report)
        } catch let error as ReportOutbox.EnqueueError {
            await reload()
            return .failed(error == .tooManyUnsent ? "too_many_unsent" : "storage")
        } catch {
            return .failed("storage")
        }
        await reload()
        guard environment.isLive() else { return .queuedOffline }
        await outbox.flush()
        await reload()
        return await phase(of: report.key, in: outbox)
    }

    func retryDelivery(_ key: String) async -> ReportFormModel.Phase {
        guard let outbox = account?.outbox else { return .failed("signed_out") }
        await outbox.retry(key)
        await reload()
        return await phase(of: key, in: outbox)
    }

    func discardReport(_ key: String) async {
        await account?.outbox.discard(key)
        await reload()
    }

    func makeContext() -> ReportContext? {
        guard let hash = account?.hash else { return nil }
        return ReportContext(
            device: environment.device(), appVersion: environment.appVersion, build: environment.runningBuild(), accountID: hash
        )
    }

    private func phase(of key: String, in outbox: ReportOutbox) async -> ReportFormModel.Phase {
        switch await outbox.reports().first(where: { $0.key == key })?.delivery {
        case .sent(let number)?: .sent(number)
        case .failed(let reason)?: .failed(reason)
        case .waiting?, .sending?: .queuedOffline
        case nil: .failed("missing")
        }
    }

    private func deliver() async {
        if isAvailable, environment.isLive(), let outbox = account?.outbox {
            await outbox.flush()
            await outbox.refreshStatuses()
            await outbox.prune()
        }
        await reload()
    }

    private func refreshStatuses() async {
        guard environment.isLive(), let outbox = account?.outbox else { return }
        await outbox.refreshStatuses()
        await reload()
    }

    private func refreshAvailability() async {
        guard let hash = account?.hash else { return }
        let verdict = await ReportAccess.probe(call: environment.call)
        guard account?.hash == hash else { return }
        switch verdict {
        case .available:
            availability = .available
            environment.defaults.set(true, forKey: Self.availableKey(hash))
        case .notOwner, .unsupported:
            availability = verdict
            environment.defaults.removeObject(forKey: Self.availableKey(hash))
            dismissBanner()
            sheet = nil
        case .unknown:
            break
        }
    }

    private func bindAccount() {
        let hash = environment.account().map(ReportAccountHash.of)
        guard hash != account?.hash else { return }
        account?.feed.cancel()
        account = nil
        redelivery.cancel()
        reports = []
        dismissedFixed = []
        availability = .unknown
        dismissBanner()
        sheet = nil
        guard let hash else { return }
        let outbox = ReportOutbox(
            directory: environment.directory.appending(path: hash, directoryHint: .isDirectory), accountID: hash,
            call: environment.call, now: environment.now
        )
        let feed = Task { [weak self] in
            for await _ in outbox.changes() {
                guard let self, !Task.isCancelled else { return }
                await self.reload()
            }
        }
        account = Account(hash: hash, outbox: outbox, feed: feed)
        if environment.defaults.bool(forKey: Self.availableKey(hash)) { availability = .available }
        dismissedFixed = Set(environment.defaults.stringArray(forKey: Self.dismissedKey(hash)) ?? [])
    }

    private func show(_ next: Banner) {
        bannerExpiry?.cancel()
        bannerExpiry = nil
        banner = next
        guard case .screenshot = next else { return }
        let lifetime = environment.bannerLifetime
        let pause = environment.pause
        bannerExpiry = Task { [weak self] in
            try? await pause(lifetime)
            guard !Task.isCancelled, let self, self.banner == next else { return }
            self.dismissBanner()
        }
    }

    private func sheetDidChange(from previous: Sheet?) {
        if case .form(let form)? = previous, activeForm !== form { form.dropCapture() }
        statusPoll?.cancel()
        statusPoll = nil
        guard case .track? = sheet else { return }
        let interval = environment.refreshInterval
        let pause = environment.pause
        statusPoll = Task { [weak self] in
            await self?.refreshStatuses()
            while !Task.isCancelled {
                try? await pause(interval)
                guard !Task.isCancelled, let self else { return }
                await self.refreshStatuses()
            }
        }
    }

    private static func availableKey(_ hash: String) -> String { "pal.report.available.\(hash)" }

    private static func dismissedKey(_ hash: String) -> String { "pal.report.fixed-dismissed.\(hash)" }
}
