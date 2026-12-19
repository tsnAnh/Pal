import Foundation
import PalBotProfile
import PalDesign
import PalProtocol
import PalRoster
import Observation

@MainActor
@Observable
final class BotProfileModel {
    private(set) var profile: BotProfile?
    private(set) var about: String?
    private(set) var computer: ComputerStatus?
    private(set) var notificationsOn = true
    private(set) var lookOverride: BotAvatarSpec?
    private(set) var messaging = MessagingStatuses()
    var toast: String?
    var confirmsReplacePrimary = false
    private(set) var editing: EditBotModel?
    private(set) var isSharing = false
    private(set) var isReplacingPrimary = false

    let botName: String
    private let services: BotsServices
    private let roster: RosterModel
    private let sharer: TemplateSharer
    private var notificationsWrite: Task<Void, Never>?
    private var isLoadingMessaging = false
    private var messagingIsStale = false

    private struct Snapshot: Codable, Sendable {
        let profile: BotProfile
        let notificationsOn: Bool
        let about: String?
    }

    private var snapshotKey: SurfaceKey { .screen("bot-profile", bot: botName) }
    private var computerKey: SurfaceKey { .screen("bot-profile-computer", bot: botName) }

    init(botName: String, services: BotsServices, roster: RosterModel, sharer: TemplateSharer) {
        self.botName = botName
        self.services = services
        self.roster = roster
        self.sharer = sharer
    }

    var row: BotRow? { roster.bot(named: botName) }

    var displayName: String { profile?.displayName ?? row?.displayName ?? botName }

    var isPrimary: Bool { profile?.isPrimary ?? false }

    var spec: BotAvatarSpec? { lookOverride ?? row?.spec }

    var activity: BotActivity { roster.activity(for: botName) }

    var routinesText: String? {
        guard let profile else { return nil }
        return String(localized: "\(profile.routinesEnabled) on")
    }

    func load() async {
        await showCached()
        async let loadedProfile = try? services.profiles.profile(named: botName)
        async let loadedNotifications = try? services.profiles.notificationsEnabled(for: botName)
        async let loadedComputer = try? services.profiles.computerStatus(for: botName)
        async let loadedPersona = try? services.persona(botName).load()
        let (profile, notifications, computer, persona) = await (loadedProfile, loadedNotifications, loadedComputer, loadedPersona)
        if let profile { self.profile = profile }
        if let persona { about = Self.about(persona) }
        if let notifications, notificationsWrite == nil { notificationsOn = notifications }
        if let computer {
            self.computer = computer
            services.surfaces.remember(computer, computerKey)
        }
        persistSnapshot()
    }

    var slack: MessagingStatus { messaging.slack }
    var discord: MessagingStatus { messaging.discord }

    func refreshMessaging() async {
        guard !isLoadingMessaging else { return }
        await loadMessaging()
    }

    func messagingChanged() async {
        guard !isLoadingMessaging else {
            messagingIsStale = true
            return
        }
        await loadMessaging()
    }

    func tapMessaging(_ provider: MessagingProvider, open: () -> Void) async {
        switch messaging.tap(provider) {
        case .open: open()
        case .retry:
            guard !isLoadingMessaging else { return }
            messaging.beginRetry()
            await loadMessaging()
        }
    }

    private func loadMessaging() async {
        isLoadingMessaging = true
        defer { isLoadingMessaging = false }
        repeat {
            messagingIsStale = false
            let source = ChatInstallSource.make(botName: botName, connection: roster.connection)
            guard let loaded = await ProfileMessaging.loader(botName: botName, source: source, services: services).load() else { return }
            messaging.apply(loaded)
        } while messagingIsStale
    }

    private func showCached() async {
        if computer == nil { computer = services.surfaces.remembered(ComputerStatus.self, computerKey) }
        guard profile == nil, let cached = await services.surfaces.value(Snapshot.self, snapshotKey), profile == nil else { return }
        profile = cached.profile
        if about == nil { about = cached.about }
        if notificationsWrite == nil { notificationsOn = cached.notificationsOn }
    }

    private static func about(_ persona: BotPersona) -> String? {
        let text = BotPersonaEdit.normalized(persona.description)
        return text.isEmpty ? nil : text
    }

    func reloadProfile() async {
        async let loadedProfile = try? services.profiles.profile(named: botName)
        async let loadedPersona = try? services.persona(botName).load()
        let (profile, persona) = await (loadedProfile, loadedPersona)
        if let persona { about = Self.about(persona) }
        if let profile {
            self.profile = profile
            persistSnapshot()
        }
    }

    private func persistSnapshot() {
        guard let profile else { return }
        services.surfaces.persist(Snapshot(profile: profile, notificationsOn: notificationsOn, about: about), snapshotKey)
    }

    func setNotifications(_ enabled: Bool) {
        guard enabled != notificationsOn else { return }
        let previous = notificationsOn
        notificationsOn = enabled
        let prior = notificationsWrite
        notificationsWrite = Task { [weak self] in
            await prior?.value
            guard let self else { return }
            do {
                try await services.profiles.setNotifications(enabled, for: botName)
                persistSnapshot()
            } catch is CancellationError {
            } catch {
                notificationsOn = previous
                toast = String(localized: "Couldn't update notifications")
            }
            notificationsWrite = nil
        }
    }

    func copyID() {
        Pasteboard.string = botName
        toast = String(localized: "Copied")
    }

    func replacePrimary() async {
        guard !isReplacingPrimary else { return }
        isReplacingPrimary = true
        defer { isReplacingPrimary = false }
        do {
            try await services.profiles.makePrimary(botName)
            await reloadProfile()
            roster.nudge()
        } catch {
            toast = String(localized: "Couldn't replace the primary bot")
        }
    }

    func shareTemplate() async {
        guard !isSharing else { return }
        isSharing = true
        defer { isSharing = false }
        await sharer.share(botName: botName)
    }

    func saved(look spec: BotAvatarSpec?, photo: Data?, photoChanged: Bool) async {
        if let spec { lookOverride = spec }
        if photoChanged { roster.avatarChanged(botName, photo: photo) }
        roster.pushChatIcon(for: botName, spec: spec ?? self.spec)
        await reloadProfile()
        roster.nudge()
    }

    private var currentPhoto: Data? {
        guard case .photo(let avatar)? = spec else { return nil }
        return avatar.data
    }

    func beginEditing() {
        guard let profile else { return }
        let meta = BotMeta(fields: LooklessFill.filled(profile.meta.fields, name: botName, displayName: displayName, palette: .catalog))
        let seed = BotProfileEditSeed(
            name: displayName,
            look: BotLook(name: botName, shape: meta.shape, color: meta.color),
            photo: currentPhoto
        )
        editing = EditBotModel(profile: profile, seed: seed, services: services) { [weak self] spec, photo, photoChanged in
            await self?.saved(look: spec, photo: photo, photoChanged: photoChanged)
        }
    }

    func endEditing() {
        editing = nil
    }
}

struct BotProfileEditSeed: Equatable {
    var name: String
    var look: BotLook
    var photo: Data?
}
