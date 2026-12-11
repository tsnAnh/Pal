import Foundation
import Observation
import PalProtocol

public enum ChannelCaption: Equatable, Sendable {
    case own(ChannelLevel)
    case inherited(String)

    public var text: String {
        switch self {
        case .own(let level):
            switch level {
            case .channel: String(localized: "Set for this channel only")
            case .space: String(localized: "Set for all channels here")
            case .defaults, .builtin: String(localized: "Set as the default")
            }
        case .inherited(let name):
            String(localized: "Inherited from \(name)")
        }
    }

    public var isOwn: Bool {
        if case .own = self { return true }
        return false
    }
}

@MainActor
@Observable
public final class ChannelSettingsModel {
    public enum Phase: Equatable, Sendable {
        case loading
        case ready
        case failed(ChatInstallClientError)
    }

    public enum Notice: Hashable, Sendable {
        case refreshFailed
        case loadFailed
        case notSaved
        case changedElsewhere
        case offline

        public var text: String {
            switch self {
            case .refreshFailed: String(localized: "Couldn't refresh channels")
            case .loadFailed: String(localized: "Couldn't load this channel")
            case .notSaved: String(localized: "Couldn't save your change")
            case .changedElsewhere: String(localized: "These settings changed somewhere else. Check them and try again.")
            case .offline: String(localized: "Can't reach your bot right now")
            }
        }
    }

    public private(set) var phase = Phase.loading
    public private(set) var spaces: [ChannelSpaceWire] = []
    public private(set) var selection: ChannelScopeWire?
    public private(set) var detail: ChannelSettingsWire?
    public private(set) var notice: Notice?
    public private(set) var isSaving = false

    private let client: any ChannelSettingsClient

    public init(client: any ChannelSettingsClient) {
        self.client = client
    }

    public var platforms: [ChannelPlatform] {
        ChannelPlatform.allCases.filter { platform in spaces.contains { $0.platform == platform } }
    }

    public func spaces(for platform: ChannelPlatform) -> [ChannelSpaceWire] {
        spaces.filter { $0.platform == platform }
    }

    public func load() async {
        if phase != .ready { phase = .loading }
        await refresh()
    }

    public func refresh() async {
        await reloadSpaces()
        if let selection { await loadDetail(selection) }
    }

    public func select(_ scope: ChannelScopeWire?) async {
        guard scope != selection else { return }
        selection = scope
        notice = nil
        if detail?.scope != scope { detail = nil }
        if let scope { await loadDetail(scope) }
    }

    public func reloadSelection() async {
        guard let selection else { return }
        notice = nil
        await loadDetail(selection)
    }

    public func dismissNotice() { notice = nil }

    public func setEnabled(_ value: Bool) async { await apply(.enabled(value)) }

    public func setMode(_ value: ChannelReplyMode) async { await apply(.mode(value)) }

    public func setInstructions(_ text: String) async { await apply(.instructions(Self.blankAsDefault(text))) }

    public func setModel(_ text: String) async { await apply(.model(Self.blankAsDefault(text))) }

    public func setSkills(_ text: String) async {
        let names = text.split(whereSeparator: { $0 == "," || $0.isNewline })
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
        await apply(.skills(names.isEmpty ? nil : names))
    }

    public func backToDefault(_ field: ChannelField) async { await apply(.backToDefault(field)) }

    public func canGoBackToDefault(_ field: ChannelField) -> Bool {
        guard let settings = detail?.settings else { return false }
        return ChannelEdit.backToDefault(field).isCleared(in: settings) == false
    }

    public func caption(_ field: ChannelField) -> ChannelCaption? {
        guard let detail else { return nil }
        guard let source = detail.effective.sources[field.rawValue], source.level != .builtin else {
            return .inherited(String(localized: "Built-in"))
        }
        if source == detail.scope || (source.level == .channel && source.channelId == detail.scope.channelId) {
            return .own(detail.scope.level)
        }
        return .inherited(name(of: source))
    }

    public func title(of scope: ChannelScopeWire) -> String {
        switch scope.level {
        case .defaults, .builtin: String(localized: "Defaults")
        case .space: spaceName(scope)
        case .channel: channelName(scope)
        }
    }

    public func subtitle(of scope: ChannelScopeWire) -> String {
        let platform = Self.displayName(scope.platform)
        return scope.level == .channel ? platform + " · " + spaceName(scope) : platform
    }

    public static func displayName(_ platform: ChannelPlatform) -> String {
        switch platform {
        case .slack: String(localized: "Slack")
        case .discord: String(localized: "Discord")
        }
    }

    private func name(of source: ChannelScopeWire) -> String {
        switch source.level {
        case .builtin: String(localized: "Built-in")
        case .defaults: String(localized: "Defaults")
        case .space: spaceName(source)
        case .channel: channelName(source)
        }
    }

    private func spaceName(_ scope: ChannelScopeWire) -> String {
        if let found = spaces.first(where: { $0.platform == scope.platform && $0.spaceId == scope.spaceId }) { return found.name }
        return scope.platform == .slack ? String(localized: "Workspace") : String(localized: "Server")
    }

    private func channelName(_ scope: ChannelScopeWire) -> String {
        let found = spaces.lazy.filter { $0.platform == scope.platform }.flatMap(\.channels).first { $0.id == scope.channelId }
        return found?.name ?? String(localized: "Channel")
    }

    private func reloadSpaces() async {
        do {
            let fresh = try await client.spaces()
            spaces = fresh.spaces
            phase = .ready
            if notice == .refreshFailed { notice = nil }
        } catch is CancellationError {
        } catch {
            if phase == .ready { notice = .refreshFailed } else { phase = .failed(ChatInstallClientError(error)) }
        }
    }

    private func loadDetail(_ scope: ChannelScopeWire) async {
        do {
            let fresh = try await client.settings(scope)
            if selection == scope { detail = fresh }
            if notice == .loadFailed { notice = nil }
        } catch is CancellationError {
        } catch {
            if selection == scope { notice = .loadFailed }
        }
    }

    private func apply(_ edit: ChannelEdit) async {
        guard let current = detail, !isSaving else { return }
        let optimistic = current.applying(edit)
        guard optimistic.settings != current.settings else { return }
        isSaving = true
        notice = nil
        defer { isSaving = false }
        detail = optimistic
        do {
            let saved = try await client.set(current.scope, edit, expectedRevision: current.revision)
            if selection == current.scope { detail = saved }
            await refreshList(after: saved)
        } catch is CancellationError {
            restore(current)
        } catch ChatInstallClientError.staleRevision {
            restore(current)
            await loadDetail(current.scope)
            notice = .changedElsewhere
        } catch {
            restore(current)
            notice = ChatInstallClientError(error).isUnreachable ? .offline : .notSaved
        }
    }

    private func restore(_ previous: ChannelSettingsWire) {
        if selection == previous.scope { detail = previous }
    }

    private func refreshList(after saved: ChannelSettingsWire) async {
        guard saved.scope.level == .channel else {
            await reloadSpaces()
            return
        }
        spaces = spaces.map { space in
            guard space.platform == saved.scope.platform else { return space }
            var copy = space
            copy.channels = space.channels.map { channel in
                guard channel.id == saved.scope.channelId else { return channel }
                var updated = channel
                if let enabled = saved.effective.values.enabled { updated.enabled = enabled }
                if let mode = saved.effective.values.mode { updated.mode = mode }
                return updated
            }
            return copy
        }
    }

    private static func blankAsDefault(_ text: String) -> String? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }
}

extension ChannelEdit {
    fileprivate func isCleared(in settings: ChannelFieldsWire) -> Bool {
        switch field {
        case .enabled: settings.enabled == nil
        case .instructions: settings.instructions == nil
        case .model: settings.model == nil
        case .skills: settings.skills == nil
        case .mode: settings.mode == nil
        }
    }
}

extension ChannelSettingsWire {
    fileprivate func applying(_ edit: ChannelEdit) -> ChannelSettingsWire {
        var copy = self
        switch edit {
        case .enabled(let value): copy.write(\.enabled, .enabled, value)
        case .instructions(let value): copy.write(\.instructions, .instructions, value)
        case .model(let value): copy.write(\.model, .model, value)
        case .skills(let value): copy.write(\.skills, .skills, value)
        case .mode(let value): copy.write(\.mode, .mode, value)
        }
        return copy
    }

    private mutating func write<Value>(_ key: WritableKeyPath<ChannelFieldsWire, Value?>, _ field: ChannelField, _ value: Value?) {
        settings[keyPath: key] = value
        guard let value else { return }
        effective.values[keyPath: key] = value
        effective.sources[field.rawValue] = scope
    }
}
