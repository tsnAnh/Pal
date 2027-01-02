import Foundation
import Observation
import PalBotProfile
import PalProtocol

struct RoutineRunsSnapshot: Codable, Sendable {
    let runs: [RoutineRun]
    let loadedAt: Date
}

@MainActor
@Observable
final class RoutineRunsModel {
    enum Phase: Equatable {
        case loading
        case ready
        case failed
        case revoked
    }

    enum Result: Equatable {
        case loading
        case text(RoutineRunOutput)
        case notKept
        case failed
    }

    private(set) var phase: Phase = .loading
    private(set) var runs: [RoutineRun] = []
    private(set) var staleSince: Date?
    private(set) var results: [String: Result] = [:]

    let routine: Routine
    let clock: RoutineRunClock
    @ObservationIgnored private var loadedAt: Date?
    private let history: @Sendable () async throws -> [RoutineRun]
    private let readOutput: @Sendable (String) async throws -> RoutineRunOutput
    private let cache: SurfaceCache?
    private let cacheKey: SurfaceKey
    private let now: @Sendable () -> Date

    init(
        routine: Routine,
        botName: String,
        clock: RoutineRunClock? = nil,
        cache: SurfaceCache?,
        now: @escaping @Sendable () -> Date = { Date() },
        history: @escaping @Sendable () async throws -> [RoutineRun],
        output: @escaping @Sendable (String) async throws -> RoutineRunOutput
    ) {
        self.routine = routine
        self.clock = clock ?? RoutineRunClock(routineZoneID: routine.timeZoneID)
        self.cache = cache
        cacheKey = .screen("routine-runs-\(routine.id)", bot: botName)
        self.now = now
        self.history = history
        readOutput = output
    }

    func run(_ id: String) -> RoutineRun? {
        runs.first { $0.id == id }
    }

    func load() async {
        if phase == .loading, let cache, let cached = await cache.value(RoutineRunsSnapshot.self, cacheKey), phase == .loading {
            runs = cached.runs
            loadedAt = cached.loadedAt
            phase = .ready
        }
        do {
            let fresh = try await history()
            let stamp = now()
            runs = fresh
            loadedAt = stamp
            staleSince = nil
            phase = .ready
            results = results.filter { id, _ in fresh.contains { $0.id == id } }
            cache?.persist(RoutineRunsSnapshot(runs: fresh, loadedAt: stamp), cacheKey)
        } catch is CancellationError {
        } catch {
            failed(error)
        }
    }

    func loadResult(for run: RoutineRun) async {
        guard RoutineRunWording.showsResult(run.outcome) else { return }
        guard run.hasOutput else {
            results[run.id] = .notKept
            return
        }
        switch results[run.id] {
        case .loading, .text: return
        case .notKept, .failed, nil: break
        }
        results[run.id] = .loading
        do {
            let output = try await readOutput(run.id)
            if phase != .revoked { results[run.id] = .text(output) }
        } catch is CancellationError {
            results[run.id] = nil
        } catch RoutineRunOutputError.notKept {
            results[run.id] = .notKept
        } catch {
            if BotsError.classify(error) == .permissionDenied {
                revoke()
            } else {
                results[run.id] = .failed
            }
        }
    }

    private func failed(_ error: any Error) {
        if BotsError.classify(error) == .permissionDenied {
            revoke()
        } else if phase == .ready {
            staleSince = loadedAt
        } else {
            phase = .failed
        }
    }

    private func revoke() {
        runs = []
        results = [:]
        staleSince = nil
        loadedAt = nil
        phase = .revoked
        cache?.forget(cacheKey)
    }
}

@MainActor
enum RoutineRunsRender {
    static var make: ((Routine) -> RoutineRunsModel)?
}

extension RoutinesModel {
    func runsModel(for routine: Routine) -> RoutineRunsModel {
        if let make = RoutineRunsRender.make { return make(routine) }
        let service = services.routines
        let bot = botName
        let id = routine.id
        return RoutineRunsModel(
            routine: routine,
            botName: bot,
            cache: services.surfaces,
            history: { try await service.history(routine: id, profile: bot) },
            output: { run in try await service.output(run: run, routine: id, profile: bot) }
        )
    }
}

enum RoutineRunWording {
    enum Tone: Equatable {
        case success
        case danger
        case neutral
    }

    static func showsResult(_ outcome: RoutineRunOutcome) -> Bool {
        outcome == .sent || outcome == .unclear
    }

    static func label(_ outcome: RoutineRunOutcome) -> String {
        switch outcome {
        case .sent: String(localized: "Succeeded", table: "RoutineRuns")
        case .silent: String(localized: "Silent", table: "RoutineRuns")
        case .failed, .notDelivered: String(localized: "Failed", table: "RoutineRuns")
        case .running: String(localized: "Running", table: "RoutineRuns")
        case .cancelled: String(localized: "Stopped", table: "RoutineRuns")
        case .unclear: String(localized: "Unclear", table: "RoutineRuns")
        }
    }

    static func symbol(_ outcome: RoutineRunOutcome) -> String {
        switch outcome {
        case .sent: "checkmark"
        case .silent: "circle"
        case .running: "circle.dotted"
        case .unclear: "questionmark"
        case .failed, .notDelivered, .cancelled: "xmark"
        }
    }

    static func tone(_ outcome: RoutineRunOutcome) -> Tone {
        switch outcome {
        case .sent: .success
        case .failed, .notDelivered: .danger
        case .silent, .running, .cancelled, .unclear: .neutral
        }
    }

    static func summary(_ outcome: RoutineRunOutcome) -> String {
        switch outcome {
        case .sent: String(localized: "Result sent", table: "RoutineRuns")
        case .silent: String(localized: "Nothing to report, no message sent", table: "RoutineRuns")
        case .failed(let reason): reason ?? missingReason
        case .notDelivered: String(localized: "The result couldn't be delivered", table: "RoutineRuns")
        case .running: String(localized: "This run hasn't finished yet", table: "RoutineRuns")
        case .cancelled: String(localized: "Stopped before it finished", table: "RoutineRuns")
        case .unclear: String(localized: "Not confirmed that the result was sent", table: "RoutineRuns")
        }
    }

    static var missingReason: String { String(localized: "Couldn't load the failure reason", table: "RoutineRuns") }

    static func failureReason(_ outcome: RoutineRunOutcome) -> String? {
        switch outcome {
        case .failed, .notDelivered: summary(outcome)
        case .sent, .silent, .running, .cancelled, .unclear: nil
        }
    }

    static func time(_ run: RoutineRun, clock: RoutineRunClock) -> String {
        run.time.map(clock.routineTime) ?? String(localized: "Time unknown", table: "RoutineRuns")
    }

    static func viewerTime(_ run: RoutineRun, clock: RoutineRunClock) -> String? {
        run.time.flatMap(clock.viewerTime).map { String(localized: "(your time \($0))", table: "RoutineRuns") }
    }

    static func zoneLine(clock: RoutineRunClock, at date: Date) -> String {
        let identifier = clock.routineZone.identifier
        let zone = ScheduleCaption.zoneName(identifier).map { "\($0) (\(identifier))" } ?? identifier
        let line = String(localized: "Time zone: \(zone)", table: "RoutineRuns")
        let offset = clock.viewerOffset(at: date)
        guard offset != 0 else { return line }
        let amount = clock.offsetAmount(at: date)
        let relation = offset < 0
            ? String(localized: "your time is \(amount) behind", table: "RoutineRuns")
            : String(localized: "your time is \(amount) ahead", table: "RoutineRuns")
        return "\(line) · \(relation)"
    }

    static func listCaption(clock: RoutineRunClock) -> String {
        let zone = ScheduleCaption.zoneName(clock.routineZone.identifier) ?? clock.routineZone.identifier
        return String(localized: "Recent runs · times in \(zone)", table: "RoutineRuns")
    }

    static func stale(since date: Date) -> String {
        let time = date.formatted(date: .omitted, time: .shortened)
        return String(localized: "Disconnected. Showing data from \(time), it may be out of date.", table: "RoutineRuns")
    }
}
