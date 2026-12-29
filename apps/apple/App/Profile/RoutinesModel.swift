import Foundation
import PalBotProfile
import PalProtocol
import Observation

@MainActor
@Observable
final class RoutinesModel {
    enum Phase: Equatable {
        case loading
        case ready
        case failed
    }

    private(set) var phase: Phase = .loading
    private(set) var routines: [Routine] = []
    private(set) var pending: Set<String> = []
    var pendingRemoval: Routine?
    var toast: String?
    var isCreating = false

    let botName: String
    let botDisplayName: String
    let focus: String?
    private let services: BotsServices
    private let list: @Sendable () async throws -> [Routine]
    @ObservationIgnored private let offerFeed: RoutineOfferFeed
    @ObservationIgnored private var seenOfferedJobs: Set<String> = []

    var offers: RoutineOffersModel { offerFeed.model }
    var focusedRoutine: String? { routines.first { $0.id == focus }?.id }

    init(
        botName: String, services: BotsServices, displayName: String? = nil, focus: String? = nil, offerFeed: RoutineOfferFeed? = nil,
        list: (@Sendable () async throws -> [Routine])? = nil
    ) {
        self.botName = botName
        botDisplayName = displayName ?? botName
        self.services = services
        self.list = list ?? { try await services.routines.list(profile: botName) }
        self.focus = focus
        self.offerFeed = offerFeed ?? services.routineOffers(botName)
        self.offerFeed.model.onChange = { [weak self] in self?.offersChanged() }
    }

    func followOffers() async {
        await offerFeed.run()
    }

    func answerOffer(_ choice: RoutineOfferChoice, _ card: RoutineOfferCard) async {
        await offers.answer(choice, card.id)
        guard choice == .add, let answered = offers.cards.first(where: { $0.id == card.id }) else { return }
        if case .added(isScheduled: false) = answered.phase { toast = RoutineOfferWording.unscheduled(answered.offer.title) }
    }

    func setOffersEnabled(_ enabled: Bool) async {
        if await !offers.setEnabled(enabled) { toast = String(localized: "Couldn't change this. Try again.") }
    }

    private func offersChanged() {
        let jobs = offers.acceptedJobs
        defer { seenOfferedJobs = jobs }
        guard !jobs.subtracting(seenOfferedJobs).isEmpty else { return }
        Task { await load() }
    }

    private var surfaceKey: SurfaceKey { .screen("routines", bot: botName) }

    func load() async {
        if phase == .loading, let cached = await services.surfaces.value([Routine].self, surfaceKey), phase == .loading {
            routines = cached
            phase = .ready
        }
        do {
            routines = try await list()
            phase = .ready
            services.surfaces.persist(routines, surfaceKey)
        } catch is CancellationError {
        } catch {
            if phase != .ready { phase = .failed }
        }
    }

    func setEnabled(_ enabled: Bool, for routine: Routine) async {
        guard !pending.contains(routine.id), let index = routines.firstIndex(where: { $0.id == routine.id }) else { return }
        pending.insert(routine.id)
        routines[index].isEnabled = enabled
        defer { pending.remove(routine.id) }
        do {
            try await services.routines.setEnabled(enabled, routine: routine.id, profile: botName)
            services.surfaces.persist(routines, surfaceKey)
        } catch is CancellationError {
        } catch {
            if let current = routines.firstIndex(where: { $0.id == routine.id }) { routines[current].isEnabled = !enabled }
            toast = String(localized: "Couldn't update the routine")
        }
    }

    func remove(_ routine: Routine) async {
        pendingRemoval = nil
        do {
            try await services.routines.remove(routine: routine.id, profile: botName)
            routines.removeAll { $0.id == routine.id }
            services.surfaces.persist(routines, surfaceKey)
        } catch is CancellationError {
        } catch {
            toast = String(localized: "Couldn't delete the routine")
        }
    }

    func creationModel() -> NewRoutineModel {
        NewRoutineModel(botName: botName, services: services) { [weak self] in
            await self?.load()
        }
    }
}

@MainActor
@Observable
final class NewRoutineModel {
    enum Preview: Equatable {
        case idle
        case checking
        case accepted(SchedulePreview)
        case refused(String)
    }

    var title = ""
    var prompt = ""
    var schedule = "" {
        didSet { if schedule != oldValue { schedulePreviewTask() } }
    }
    private(set) var preview: Preview = .idle
    private(set) var isSaving = false
    private(set) var failure: String?

    private let botName: String
    private let services: BotsServices
    private let onCreated: () async -> Void
    private var previewTask: Task<Void, Never>?

    static let debounce: Duration = .milliseconds(450)

    init(botName: String, services: BotsServices, onCreated: @escaping () async -> Void) {
        self.botName = botName
        self.services = services
        self.onCreated = onCreated
    }

    private var trimmedTitle: String { title.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var trimmedPrompt: String { prompt.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var trimmedSchedule: String { schedule.trimmingCharacters(in: .whitespacesAndNewlines) }

    var canSave: Bool {
        if case .accepted = preview { return !trimmedTitle.isEmpty && !trimmedPrompt.isEmpty && !isSaving }
        return false
    }

    private func schedulePreviewTask() {
        previewTask?.cancel()
        failure = nil
        guard !trimmedSchedule.isEmpty else {
            preview = .idle
            return
        }
        preview = .checking
        let phrase = trimmedSchedule
        previewTask = Task { [weak self] in
            try? await Task.sleep(for: Self.debounce)
            guard let self, !Task.isCancelled else { return }
            do {
                let result = try await services.routines.preview(schedule: phrase, profile: botName)
                guard !Task.isCancelled else { return }
                preview = .accepted(result)
            } catch let RoutineError.scheduleRefused(reason) {
                guard !Task.isCancelled else { return }
                preview = .refused(reason.message)
            } catch is CancellationError {
            } catch {
                guard !Task.isCancelled else { return }
                preview = .refused(String(localized: "Couldn't check that schedule. Try again."))
            }
        }
    }

    func save() async -> Bool {
        guard canSave else { return false }
        isSaving = true
        failure = nil
        defer { isSaving = false }
        do {
            try await services.routines.add(title: trimmedTitle, prompt: trimmedPrompt, schedule: trimmedSchedule, profile: botName)
        } catch let RoutineError.scheduleRefused(reason) {
            preview = .refused(reason.message)
            return false
        } catch {
            failure = String(localized: "Couldn't create the routine. Try again.")
            return false
        }
        await onCreated()
        return true
    }
}
