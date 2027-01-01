import Foundation
import Observation
import PalProtocol

@MainActor
@Observable
public final class StorageModel {
    public typealias Usage = SettingsWire.StorageUsage
    public typealias Pause = @Sendable () async throws -> Void

    public enum SaveFailure: Equatable, Sendable {
        case automatic
        case limit
    }

    public private(set) var usage: Usage?
    public private(set) var loadFailure: String?
    public private(set) var preview: SettingsWire.StorageCleanPreview?
    public private(set) var isCleaning = false
    public private(set) var freedBytes: Int64?
    public private(set) var cleanFailed = false
    public private(set) var saveFailure: SaveFailure?
    public private(set) var isSaving = false

    @ObservationIgnored private let pause: Pause
    private static let quietPollsBeforeGivingUp = 45

    public init(cached: Usage? = nil, pause: @escaping Pause = { try await Task.sleep(for: .seconds(2)) }) {
        usage = cached
        self.pause = pause
    }

    public func restore(_ cached: Usage?) {
        if usage == nil { usage = cached }
    }

    public func load(api: SettingsAPI) async {
        await refresh(api: api)
        while !Task.isCancelled, let current = usage, loadFailure == nil, !current.measured {
            do { try await pause() } catch { return }
            await refresh(api: api)
        }
        if usage?.cleaning == true, !isCleaning { await finishCleaning(since: usage?.lastCleanAt, api: api) }
        if !isCleaning { await refreshPreview(api: api) }
    }

    private func refresh(api: SettingsAPI) async {
        do {
            usage = try await api.storageUsage()
            loadFailure = nil
        } catch is CancellationError {
            return
        } catch {
            loadFailure = SettingsFailure(error).message
        }
    }

    private func refreshPreview(api: SettingsAPI) async {
        guard usage?.measured == true, let fresh = try? await api.storageCleanPreview() else { return }
        preview = fresh
    }

    public func clean(api: SettingsAPI) async {
        guard !isCleaning else { return }
        cleanFailed = false
        freedBytes = nil
        isCleaning = true
        let before = usage?.lastCleanAt
        do {
            _ = try await api.startStorageClean()
        } catch {
            isCleaning = false
            cleanFailed = !(error is CancellationError)
            return
        }
        await finishCleaning(since: before, api: api)
        await refreshPreview(api: api)
    }

    private func finishCleaning(since before: Double?, api: SettingsAPI) async {
        isCleaning = true
        defer { isCleaning = false }
        var quietPolls = 0
        while quietPolls < Self.quietPollsBeforeGivingUp {
            do { try await pause() } catch { return }
            await refresh(api: api)
            guard let current = usage, loadFailure == nil, !current.cleaning else {
                quietPolls += loadFailure == nil ? 0 : 1
                continue
            }
            if current.lastCleanAt != before {
                freedBytes = current.lastCleanBytes
                return
            }
            quietPolls += 1
        }
        cleanFailed = true
    }

    public func setAutomatic(_ enabled: Bool, api: SettingsAPI) async {
        await save(.automatic) { try await api.setStorageAutomatic(enabled) }
    }

    public func setLimit(bot: String, gigabytes: Int, api: SettingsAPI) async {
        await save(.limit) { try await api.setStorageLimit(bot: bot, gigabytes: gigabytes) }
    }

    private func save(_ failure: SaveFailure, _ change: () async throws -> Usage) async {
        guard !isSaving else { return }
        isSaving = true
        saveFailure = nil
        defer { isSaving = false }
        do {
            usage = try await change()
        } catch is CancellationError {
            return
        } catch {
            saveFailure = failure
        }
    }
}

public struct StorageOverview: Equatable, Sendable {
    public enum Level: Equatable, Sendable {
        case plenty
        case low
        case full
        case overBudget
    }

    public let level: Level
    public let bots: Int64
    public let shared: Int64
    public let other: Int64

    public init(_ usage: SettingsWire.StorageUsage) {
        bots = usage.bots.reduce(0) { $0 + $1.bytes }
        shared = usage.shared.reduce(0) { $0 + $1.bytes }
        other = max(0, usage.totalBytes - usage.freeBytes - bots - shared)
        let refuses = usage.mode == "protect" || usage.mode == "enforce"
        level = switch usage.level {
        case "critical" where refuses: .full
        case _ where refuses && usage.budgetBytes > 0 && usage.usedBytes > usage.budgetBytes: .overBudget
        case "low", "high", "critical": .low
        default: .plenty
        }
    }
}
