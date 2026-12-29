import Foundation
import PalBotProfile
import PalConnect
import PalDiagnostics

extension ConnectAppsModel {
    var deskContext: ConnectDeskContext {
        ConnectDeskContext(botName: botName, bot: botInstall, t3Reach: t3Reach, busy: busy, failures: failures)
    }

    func listRow(for listed: ConnectApp) -> ConnectListRow {
        ConnectDesk.row(for: listed, context: deskContext)
    }

    var rowCacheKey: ConnectRowCache.Key {
        ConnectRowCache.Key(revision: catalogRevision, busy: busy, failures: failures, t3Reach: t3Reach, bot: botInstall)
    }

    func cachedEntries() -> [ConnectDeskEntry] {
        let key = rowCacheKey
        if let held = rowCache, held.key == key { return held.entries }
        rowBuilds += 1
        let entries = ConnectDesk.entries(in: catalog, context: deskContext)
        rowCache = ConnectRowCache(key: key, entries: entries)
        return entries
    }

    func performRowAction(_ app: ConnectApp, state: ConnectRowState) {
        guard state.actionTitle != nil else { return }
        if state == .notAllowed {
            Task { await allow(app) }
        } else if app.isOnePassword {
            openDetails(app)
        } else if app.isT3Code, state != .connected {
            openT3Code()
        } else if app.isShopify, state != .connected {
            openShopify()
        } else if case .custom = app.source {
            manage(app)
        } else if app.isBotApp {
            openSlack()
        } else if app.oauthClientEntry != nil {
            oauthClientAction(app)
        } else if state == .connected, !app.requiresToken {
            manageAccounts(app)
        } else {
            Task { await connect(app) }
        }
    }
}

extension ConnectAppsModel {
    var openDetailsRoute: ConnectorDetailsRoute? { details }

    func openDetails(_ app: ConnectApp) {
        guard app.opensDetails else { return }
        detailsModels[app.id] = nil
        details = ConnectorDetailsRoute(appID: app.id)
    }

    func openDetails(appID: String?) {
        guard let appID, let app = catalog.apps.first(where: { $0.id == appID }) else { return }
        openDetails(app)
    }

    func land(on appID: String?, setup: AppsSetupRequest?) {
        guard let setup, setup.isPending, let app = catalog.apps.first(where: { $0.id == appID }) else {
            openDetails(appID: appID)
            return
        }
        setup.consume()
        let state = listRow(for: app).state
        switch state {
        case .connect, .setUp, .needsAttention: performRowAction(app, state: state)
        case .connected, .notAllowed, .waiting, .unavailable: openDetails(app)
        }
    }

    func closeDetails() {
        details = nil
        releaseUnusedDetailsModels()
    }

    func releaseUnusedDetailsModels() {
        let open = Set([details].compactMap { $0?.appID })
        detailsModels = detailsModels.filter { open.contains($0.key) }
    }

    func detailsModel(appID: String) -> ConnectorDetailsModel? {
        if let held = detailsModels[appID] { return held }
        guard let app = catalog.apps.first(where: { $0.id == appID }) else { return nil }
        let created = ConnectorDetailsModel(app: app, parent: self)
        detailsModels[appID] = created
        return created
    }

    func tapDeskApp(_ entry: ConnectDeskEntry) {
        if entry.app.opensDetails {
            openDetails(entry.app)
        } else {
            performRowAction(entry.app, state: entry.row.state)
        }
    }
}

extension ConnectAppsModel {
    func allow(_ app: ConnectApp) async {
        guard case .catalog(let entry) = app.source, !busy.contains(app.id) else { return }
        busy.insert(app.id)
        failures[app.id] = nil
        defer { busy.remove(app.id) }
        do {
            try await access.setAllowed(true, connector: entry.slug, bot: profile ?? "default")
        } catch {
            fail(app, String(localized: "Couldn't allow \(app.name). Try again.", table: "PermissionAccess"))
            return
        }
        await reload()
    }

    func setAccess(_ allowed: Bool, bot: String, in grants: ConnectorGrantsModel) async {
        if await grants.setAllowed(allowed, bot: bot), bot == (profile ?? "default") { await reload() }
    }
}
