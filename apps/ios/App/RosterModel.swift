import Foundation
import PalChat
import PalClient
import PalDesign
import PalDiagnostics
import PalProtocol
import PalRoster
import Observation

struct BotRow: Identifiable, Equatable {
    let name: String
    let isDefault: Bool
    var isPrimary: Bool
    var isPinned: Bool
    var isHidden = false
    var isUnread = false
    var displayName: String
    let conversationID: String?
    let preview: ClassifiedPreview
    let lastActive: Date?
    let spec: BotAvatarSpec
    let accent: BotAccent?
    let usesPrimaryLook: Bool
    let sessionIDs: Set<String>

    var id: String { name }

    var searchBot: SearchBot { SearchBot(name: name, displayName: displayName, sessionIDs: sessionIDs) }
}

private struct AssetWire: Decodable {
    var found: Bool
    var data: String?
}

@MainActor
@Observable
final class RosterModel {
    private static let retiredChatCachePrefix = "chat-"

    private(set) var bots: [BotRow] = []
    private(set) var isLoaded = false
    private(set) var link: GatewayLink = .reconnecting
    private(set) var live: [String: BotLiveState] = [:]
    private(set) var activityEpoch = 0
    private(set) var celebrating: Set<String> = []
    private(set) var capabilities = RosterCapabilities()
    private(set) var adminError: BotAdminError?
    var drafts: [String: String] = [:]

    let connection: ConnectionModel
    private var photos: [String: Data] = [:]
    private var feed: RosterLiveFeed?
    private var serverBots: [BotRow] = []
    private var provisional: [String: BotRow] = [:]
    private var pinOverrides: [String: Bool] = [:]
    private var hideOverrides: [String: Bool] = [:]
    private var titleOverrides: [String: String] = [:]
    private var deleted: Set<String> = []
    private var unread: Set<String> = []
    private var marksAccount: String?
    private var primaryOverride: String?
    var pendingIntros: [String: BotIntro] = [:]
    private var photoChecked: Set<String> = []
    private var lastSnapshot: RosterSnapshot?
    @ObservationIgnored private var appliedActivities: [String: BotActivity] = [:]
    private var lastPersisted: RosterCacheEntry?
    private var profiles: [RosterProfile] = []
    @ObservationIgnored private var order = RosterOrder()

    init(connection: ConnectionModel) {
        self.connection = connection
        hydrateFromCache()
    }

    var hasContent: Bool { !bots.isEmpty }

    func reset() {
        assignIfChanged(\.bots, [])
        serverBots = []
        provisional = [:]
        pinOverrides = [:]
        hideOverrides = [:]
        titleOverrides = [:]
        deleted = []
        unread = []
        marksAccount = nil
        primaryOverride = nil
        pendingIntros = [:]
        photos = [:]
        photoChecked = []
        profiles = []
        order = RosterOrder()
        lastSnapshot = nil
        lastPersisted = nil
        appliedActivities = [:]
        assignIfChanged(\.live, [:])
        drafts = [:]
        assignIfChanged(\.isLoaded, false)
    }

    private func hydrateFromCache() {
        guard !connection.baseURLText.isEmpty,
              let entry = PalPerf.mainDiskRead({ connection.cache.load(RosterCacheEntry.self, name: RosterCache.name, account: connection.accountKey) })
        else { return }
        let cached = entry.profiles.compactMap(RosterProfile.init)
        guard !cached.isEmpty else { return }
        photos = entry.photos
        assignIfChanged(\.capabilities, entry.capabilities)
        lastPersisted = entry
        syncMarks()
        profiles = cached
        rebuildServerBots()
        publish()
        LaunchClock.mark("roster hydrated from cache (\(cached.count) bots)", on: .osLog())
    }

    private func rebuildServerBots() {
        let senders = profiles.map { PreviewSender(name: $0.name, displayName: $0.resolvedDisplayName) }
        serverBots = profiles.map { row(from: $0, senders: senders) }
    }

    private func persist(_ snapshot: RosterSnapshot) {
        guard !snapshot.profiles.isEmpty else { return }
        let entry = RosterCache.entry(from: snapshot, photos: photos)
        if let lastPersisted, lastPersisted.hasSameContent(as: entry) { return }
        lastPersisted = entry
        connection.cache.save(entry, name: RosterCache.name, account: connection.accountKey)
    }

    private func fetchAvatars(_ names: [String]) async -> [String: Data] {
        guard !names.isEmpty else { return [:] }
        return await withTaskGroup(of: (String, Data?).self) { group in
            for name in names { group.addTask { (name, await self.fetchAvatar(name)) } }
            var fetched: [String: Data] = [:]
            for await (name, data) in group { if let data { fetched[name] = data } }
            return fetched
        }
    }

    private func revalidatePhotos(_ names: [String]) {
        guard !names.isEmpty else { return }
        photoChecked.formUnion(names)
        Task {
            let fresh = await fetchAvatars(names)
            var changed = false
            for (name, data) in fresh where photos[name] != data {
                photos[name] = data
                changed = true
            }
            guard changed, isLoaded else { return }
            rebuildServerBots()
            publish()
            if let lastSnapshot { persist(lastSnapshot) }
        }
    }

    var visibleBots: [BotRow] { bots.filter { !$0.isHidden } }
    var hiddenBots: [BotRow] { bots.filter(\.isHidden) }

    var pinned: [BotRow] { visibleBots.filter(\.isPinned) }

    var rows: [BotRow] { visibleBots.filter { !$0.isPinned } }

    var accentBot: BotRow? { pinned.first ?? visibleBots.first(where: \.isPrimary) }

    var replacementPrimaries: [BotRow] { bots.filter { !$0.isPrimary } }

    var searchBots: [SearchBot] {
        let leading = bots.filter { $0.isPinned || $0.isPrimary }.sorted { ($0.isPinned ? 0 : 1, $0.isPrimary ? 0 : 1) < ($1.isPinned ? 0 : 1, $1.isPrimary ? 0 : 1) }
        return (leading + bots.filter { !($0.isPinned || $0.isPrimary) }).map(\.searchBot)
    }

    func bot(named name: String) -> BotRow? {
        bots.first { $0.name == name }
    }

    func botName(forSessionID sessionID: String) -> String? {
        bots.first { $0.sessionIDs.contains(sessionID) }?.name
    }

    func activity(for name: String) -> BotActivity {
        _ = activityEpoch
        return BotActivity.derive(link: link, live: live[name], hasLocalPrompt: false, now: Date())
    }

    func avatarMood(for name: String) -> AvatarMood {
        celebrating.contains(name) ? .done : activity(for: name).avatarMood
    }

    func takeIntro(for name: String) -> BotIntro? {
        pendingIntros.removeValue(forKey: name)
    }

    func dismissAdminError() {
        adminError = nil
    }

    private func celebrateFinishedWork(previous: [String: BotActivity]) {
        for (name, before) in previous where before == .working && activity(for: name) == .idle {
            celebrating.insert(name)
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(AvatarMood.doneDuration))
                self?.celebrating.remove(name)
            }
        }
    }

    @ObservationIgnored var gatewayEventSink: (@Sendable (GatewayEvent) -> Void)?

    func runLive() async {
        guard feed == nil, let client = connection.client else { return }
        let presence = client.presence
        let sink = gatewayEventSink
        let feed = RosterLiveFeed(
            connect: { try await client.shared(reach: .offerTarget) },
            onEvent: {
                presence?.receive($0)
                sink?($0)
            },
            diagnostics: .osLog()
        )
        self.feed = feed
        await feed.start()
        await withTaskCancellationHandler {
            for await update in feed.updates {
                switch update {
                case .link(let next): link = next
                case .snapshot(let snapshot): await apply(snapshot)
                }
            }
        } onCancel: {
            Task { await feed.stop() }
        }
        self.feed = nil
    }

    func nudge() {
        guard let feed else { return }
        Task { await feed.nudge() }
    }

    func avatarChanged(_ name: String, photo: Data?) {
        photos[name] = photo
        rebuildServerBots()
        publish()
        nudge()
    }

    private var admin: BotAdmin {
        BotAdmin(gateway: gateway, diagnostics: .osLog())
    }

    var gateway: RosterGateway {
        let connection = connection
        return RosterGateway { method, params in try await connection.rpc(method, params) }
    }

    func setPinned(_ bot: BotRow, pinned: Bool) {
        guard bot.isPinned != pinned else { return }
        pinOverrides[bot.name] = pinned
        publish()
        let name = bot.name
        Task {
            do {
                try await admin.setPinned(name, pinned: pinned)
                nudge()
            } catch {
                pinOverrides[name] = nil
                adminError = BotAdminError.classify(error)
                publish()
            }
        }
    }

    func setHidden(_ bot: BotRow, hidden: Bool) {
        guard bot.isHidden != hidden else { return }
        hideOverrides[bot.name] = hidden
        publish()
        let name = bot.name
        Task {
            do {
                try await admin.setHidden(name, hidden: hidden)
                nudge()
            } catch {
                hideOverrides[name] = nil
                adminError = BotAdminError.classify(error)
                publish()
            }
        }
    }

    func rename(_ bot: BotRow, to proposed: String) async throws {
        let title = proposed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard title != bot.displayName else { return }
        try await admin.rename(bot.name, isPrimary: bot.isPrimary, to: title)
        titleOverrides[bot.name] = title
        publish()
        nudge()
    }

    func delete(_ bot: BotRow) async {
        guard !bot.isPrimary else { return }
        do {
            try await admin.delete(bot.name)
        } catch is CancellationError {
            return
        } catch {
            report(error)
            return
        }
        deleted.insert(bot.name)
        LocalBotMarks(account: connection.accountKey).markRead(bot.name)
        unread.remove(bot.name)
        publish()
        nudge()
    }

    func report(_ error: any Error) {
        adminError = BotAdminError.classify(error)
    }

    func markUnread(_ bot: BotRow) {
        syncMarks()
        LocalBotMarks(account: connection.accountKey).markUnread(bot.name)
        unread.insert(bot.name)
        publish()
    }

    func markRead(_ name: String) {
        guard unread.contains(name) else { return }
        LocalBotMarks(account: connection.accountKey).markRead(name)
        unread.remove(name)
        publish()
    }

    func copyConversationID(_ bot: BotRow) {
        guard let id = bot.conversationID else { return }
        Pasteboard.string = id
    }

    func makePrimary(_ bot: BotRow) {
        guard !bot.isPrimary else { return }
        primaryOverride = bot.name
        publish()
        let name = bot.name
        Task {
            do {
                try await admin.makePrimary(name)
                nudge()
            } catch {
                primaryOverride = nil
                adminError = BotAdminError.classify(error)
                publish()
            }
        }
    }

    func create(_ request: NewBotRequest, spec: BotAvatarSpec) async throws -> CreatedBot {
        let provisioner = BotProvisioner(gateway: gateway, diagnostics: .osLog())
        let created = try await provisioner.create(request)
        pendingIntros[created.name] = BotIntro.forGateway(greetsUnprompted: created.greetsUnprompted)
        provisional[created.name] = BotRow(
            name: created.name,
            isDefault: false,
            isPrimary: false,
            isPinned: false,
            displayName: created.displayName,
            conversationID: nil,
            preview: ClassifiedPreview(kind: .plain, text: ""),
            lastActive: Date(),
            spec: spec,
            accent: nil,
            usesPrimaryLook: false,
            sessionIDs: []
        )
        publish()
        nudge()
        return created
    }

    func apply(_ snapshot: RosterSnapshot) async {
        let change = RosterSnapshotChange(from: lastSnapshot, to: snapshot)
        let profiles = change.profiles
            ? snapshot.profiles.compactMap(RosterProfile.init) : self.profiles
        let avatarNames = Set(profiles.filter(\.hasAvatar).map(\.name))
        let uncached = avatarNames.filter { photos[$0] == nil }.sorted()
        let fetched = await fetchAvatars(uncached)
        let previous = currentActivities()
        let activityShifted = previous != appliedActivities
        if change.isEmpty, fetched.isEmpty, !activityShifted {
            PalPerf.event("roster.apply.skipped")
            return
        }

        let perf = PalPerf.begin("roster.apply"); defer { perf.end() }
        photoChecked.formUnion(fetched.keys)
        photos.merge(fetched) { _, fresh in fresh }
        if change.profiles { photos = photos.filter { avatarNames.contains($0.key) } }
        assignIfChanged(\.live, snapshot.live)
        if activityShifted { activityEpoch += 1 }
        assignIfChanged(\.capabilities, snapshot.capabilities)
        celebrateFinishedWork(previous: previous)
        let rebuild = change.profiles || !fetched.isEmpty
        if rebuild {
            reconcileOverrides(with: profiles)
            syncMarks()
            LocalBotMarks(account: connection.accountKey).prune(keeping: Set(profiles.map(\.name)))
            unread.formIntersection(profiles.map(\.name))
            self.profiles = profiles
            rebuildServerBots()
            for name in serverBots.map(\.name) { provisional[name] = nil }
            publish()
        }
        let firstSnapshot = !isLoaded
        assignIfChanged(\.isLoaded, true)
        lastSnapshot = snapshot
        appliedActivities = currentActivities()
        if rebuild || change.capabilities { persist(snapshot) }
        if firstSnapshot {
            didApplyFirstSnapshot(profiles)
            if !profiles.isEmpty {
                connection.cache.prune(account: connection.accountKey, prefix: Self.retiredChatCachePrefix, keeping: [])
                connection.cache.prune(
                    account: connection.accountKey,
                    prefix: CachedTimeline.namePrefix,
                    keeping: Set(profiles.map { CachedTimeline.cacheName(forBot: $0.name) })
                )
            }
        }
        revalidatePhotos(avatarNames.subtracting(photoChecked).sorted())
    }

    private func currentActivities() -> [String: BotActivity] {
        Dictionary(uniqueKeysWithValues: bots.map { ($0.name, activity(for: $0.name)) })
    }

    private func syncMarks() {
        let account = connection.accountKey
        guard marksAccount != account else { return }
        marksAccount = account
        unread = LocalBotMarks(account: account).unread
    }

    private func reconcileOverrides(with profiles: [RosterProfile]) {
        for profile in profiles {
            if pinOverrides[profile.name] == profile.botMeta.isPinned { pinOverrides[profile.name] = nil }
            if hideOverrides[profile.name] == profile.botMeta.isHidden { hideOverrides[profile.name] = nil }
            if titleOverrides[profile.name] == profile.resolvedDisplayName { titleOverrides[profile.name] = nil }
        }
        if let name = primaryOverride, profiles.first(where: { $0.name == name })?.isPrimary == true {
            primaryOverride = nil
        }
        deleted.formIntersection(profiles.map(\.name))
    }

    func holdReorder(_ held: Bool) {
        if order.hold(held) { publish() }
    }

    private func publish() {
        let combined = serverBots + provisional.values.filter { extra in !serverBots.contains { $0.name == extra.name } }
        let rows = Dictionary(combined.filter { !deleted.contains($0.name) }.map { ($0.name, applyingOverrides($0)) }, uniquingKeysWith: { first, _ in first })
        let names = order.arrange(rows.values.map { RosterOrder.Entry(name: $0.name, displayName: $0.displayName, lastActive: $0.lastActive) })
        assignIfChanged(\.bots, names.compactMap { rows[$0] })
    }

    private func applyingOverrides(_ bot: BotRow) -> BotRow {
        var row = bot
        row.isPinned = pinOverrides[bot.name] ?? bot.isPinned
        row.isHidden = hideOverrides[bot.name] ?? bot.isHidden
        row.isPrimary = primaryOverride.map { $0 == bot.name } ?? bot.isPrimary
        row.displayName = titleOverrides[bot.name] ?? bot.displayName
        row.isUnread = unread.contains(bot.name)
        return row
    }

    private func row(from profile: RosterProfile, senders: [PreviewSender]) -> BotRow {
        let uiMeta = LooklessFill.effectiveUIMeta(for: profile, palette: .catalog).flatMap(Self.dictionary(from:))
        let lastActive = profile.canonical?.lastActive.map { Date(timeIntervalSince1970: $0) }
        return BotRow(
            name: profile.name,
            isDefault: profile.isDefault,
            isPrimary: profile.isPrimary,
            isPinned: profile.botMeta.isPinned,
            isHidden: profile.botMeta.isHidden,
            displayName: profile.resolvedDisplayName,
            conversationID: profile.canonical?.resolvedID ?? profile.canonical?.id,
            preview: PreviewClassifier.classify(profile.canonical?.preview, senders: senders),
            lastActive: lastActive,
            spec: BotAvatarSpec(name: profile.name, uiMeta: uiMeta, photo: photos[profile.name]),
            accent: BotAccent(name: profile.name, uiMeta: uiMeta),
            usesPrimaryLook: profile.name.lowercased() == BotAvatarSpec.primaryName && !BotAvatarMeta(uiMeta: uiMeta).custom,
            sessionIDs: Set([profile.canonical?.id, profile.canonical?.resolvedID].compactMap { $0 })
        )
    }

    private func fetchAvatar(_ name: String) async -> Data? {
        guard let result = try? await connection.rpc("profiles.get_asset", ["name": .string(name), "asset": "avatar"]),
              let asset = try? result.decoded(as: AssetWire.self), asset.found,
              let url = asset.data, let comma = url.firstIndex(of: ",")
        else { return nil }
        return Data(base64Encoded: String(url[url.index(after: comma)...]))
    }

    private nonisolated static func dictionary(from value: JSONValue) -> [String: Any]? {
        guard let fields = value.objectValue else { return nil }
        return fields.mapValues(\.foundationObject)
    }
}

enum ClockTime {
    static func label(for date: Date) -> String {
        date.formatted(date: .omitted, time: .shortened)
    }
}

enum RosterTimestamp {
    static func label(for date: Date, now: Date = Date(), calendar: Calendar = .current) -> String {
        if calendar.isDate(date, inSameDayAs: now) { return ClockTime.label(for: date) }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(date, inSameDayAs: yesterday) {
            return String(localized: "Yesterday")
        }
        let startOfToday = calendar.startOfDay(for: now)
        if let weekAgo = calendar.date(byAdding: .day, value: -6, to: startOfToday), date >= weekAgo {
            return date.formatted(.dateTime.weekday(.wide))
        }
        return date.formatted(.dateTime.month(.abbreviated).day())
    }
}
