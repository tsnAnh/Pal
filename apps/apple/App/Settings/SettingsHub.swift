import Foundation
import PalProtocol
import PalSettings
import Observation
import SwiftUI

enum Loadable<Value> {
    case loading
    case loaded(Value)
    case failed(String)

    var value: Value? {
        if case .loaded(let value) = self { value } else { nil }
    }
}

enum SettingsDefaults {
    static let hapticsKey = "hermesHapticsEnabled"
    static let pushKey = "hermesPushEnabled"
}

@MainActor
@Observable
final class SettingsHub {
    let connection: ConnectionModel
    let roster: RosterModel
    let owner: OwnerProfile

    let notifications = SystemNotifications()
    let codemode = CodemodeModel()
    let summaries: SettingsSummaries
    private(set) var usageHeadline: String?
    private(set) var usageOverview: UsageOverview?
    private(set) var usageState: Loadable<UsageOverview> = .loading
    private var usageDismissals = 0
    private var lastUsageRefresh: Date?
    private(set) var aboutYou: SettingsWire.AboutYou?
    private(set) var canChangePassword = false
    var message: String?

    init(connection: ConnectionModel, roster: RosterModel) {
        self.connection = connection
        self.roster = roster
        summaries = SettingsSummaries(connection: connection, roster: roster)
        owner = OwnerProfile(
            cache: connection.cache,
            account: { [connection] in connection.accountKey },
            api: { [connection, roster] in Self.api(connection: connection, roster: roster) }
        )
    }

    private static func api(connection: ConnectionModel, roster: RosterModel) -> SettingsAPI {
        SettingsAPI(profile: roster.bots.first(where: \.isDefault)?.name) { [connection] method, params in
            try await connection.rpc(method, params)
        }
    }

    var api: SettingsAPI { Self.api(connection: connection, roster: roster) }

    func api(for profile: String?) -> SettingsAPI {
        guard let profile else { return api }
        return api.scoped(to: profile)
    }

    var deviceTimeZone: String { TimeZone.current.identifier }

    var timeZoneIsAutomatic: Bool { aboutYou?.timezoneAuto ?? false }

    var timeZoneDisplay: String {
        let identifier = timeZoneIsAutomatic ? deviceTimeZone : (aboutYou?.timezone ?? "")
        return identifier.isEmpty ? deviceTimeZone : identifier
    }

    var usageNotice: UsageNotice? {
        _ = usageDismissals
        return UsageNoticeStore(account: connection.accountKey).visible(usageOverview.flatMap(UsageNotice.init))
    }

    func dismissUsageNotice() {
        guard let notice = usageNotice else { return }
        UsageNoticeStore(account: connection.accountKey).dismiss(notice)
        usageDismissals += 1
    }

    func refreshUsageIfStale(maxAge: TimeInterval = 300) async {
        if let last = lastUsageRefresh, Date().timeIntervalSince(last) < maxAge { return }
        await refreshUsageHeadline()
    }

    var availability: SettingsAvailability {
        SettingsAvailability(
            notificationsOn: notifications.isOn, codemodeSupported: codemode.phase != .hidden,
            connectorAccessSupported: connection.supportsConnectorAccess
        )
    }

    func refresh() async {
        async let headline: Void = refreshUsageHeadline()
        async let state: Void = refreshAccountState()
        async let password: Void = refreshPasswordChange()
        async let system: Void = notifications.refresh()
        async let codemodeStatus: Void = codemode.load(api: api)
        async let tiles: Void = summaries.load(api: api)
        _ = await (headline, state, password, system, codemodeStatus, tiles)
    }

    func refreshPasswordChange() async {
        canChangePassword = await connection.canChangePassword()
    }

    private func refreshUsageHeadline() async {
        if usageState.value == nil, let cached = await connection.surfaces.value(UsageOverview.self, UsageModel.surfaceKey), usageState.value == nil {
            usageOverview = cached
            usageHeadline = cached.headlineText
            usageState = .loaded(cached)
        }
        do {
            let overview = UsageOverview(try await api.subscriptions(refresh: true))
            lastUsageRefresh = Date()
            usageOverview = overview
            usageHeadline = overview.headlineText
            usageState = .loaded(overview)
            connection.surfaces.persist(overview, UsageModel.surfaceKey)
        } catch is CancellationError {
            return
        } catch {
            lastUsageRefresh = Date()
            if usageState.value == nil {
                usageOverview = nil
                usageHeadline = nil
                usageState = .failed(SettingsFailure(error).message)
            }
        }
    }

    private func refreshAccountState() async {
        let aboutYou = try? await api.aboutYou()
        self.aboutYou = aboutYou
        if let aboutYou { owner.adopt(aboutYou) }
        await keepTimeZoneInStep()
    }

    func setTimeZoneAutomatic(_ enabled: Bool) async {
        let previous = aboutYou
        aboutYou = SettingsWire.AboutYou(
            name: previous?.name ?? "", timezone: enabled ? deviceTimeZone : (previous?.timezone ?? deviceTimeZone),
            timezoneAuto: enabled, photoVersion: previous?.photoVersion ?? ""
        )
        do {
            aboutYou = try await api.setTimeZone(automatic: enabled, identifier: enabled ? deviceTimeZone : nil)
        } catch {
            aboutYou = previous
            message = SettingsFailure(error).message
        }
    }

    func setTimeZone(_ identifier: String) async {
        let previous = aboutYou
        do {
            aboutYou = try await api.setTimeZone(automatic: false, identifier: identifier)
        } catch {
            aboutYou = previous
            message = SettingsFailure(error).message
        }
    }

    private func keepTimeZoneInStep() async {
        guard let facts = aboutYou, facts.timezoneAuto, facts.timezone != deviceTimeZone else { return }
        if let updated = try? await api.setTimeZone(automatic: true, identifier: deviceTimeZone) { aboutYou = updated }
    }
}
