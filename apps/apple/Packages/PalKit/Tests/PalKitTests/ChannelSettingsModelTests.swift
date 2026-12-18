import Foundation
import PalBotProfile
import PalProtocol
import Testing

private actor FakeChannelClient: ChannelSettingsClient {
    static let space = ChannelSpaceWire(
        platform: .slack, spaceId: "T1", name: "Titox",
        channels: [ChannelWire(id: "C1", name: "general", enabled: true, mode: .mention), ChannelWire(id: "C2", name: "random", enabled: false)]
    )

    var spacesResult = ChannelSpacesWire(spaces: [FakeChannelClient.space], revision: 1)
    var failSpaces = false
    var failSettings = false
    var failWrites = false
    var staleOnce = false
    var stored: [ChannelScopeWire: ChannelFieldsWire] = [:]
    var sources: [String: ChannelScopeWire] = [:]
    var revision = 1
    struct Write {
        var scope: ChannelScopeWire
        var edit: ChannelEdit
        var expected: Int?
    }
    var writes: [Write] = []

    func seed(_ scope: ChannelScopeWire, _ fields: ChannelFieldsWire, sources: [String: ChannelScopeWire]) {
        stored[scope] = fields
        self.sources = sources
    }

    func fail(spaces: Bool? = nil, settings: Bool? = nil, writes: Bool? = nil) {
        if let spaces { failSpaces = spaces }
        if let settings { failSettings = settings }
        if let writes { failWrites = writes }
    }

    func bumpElsewhere() {
        revision += 1
        staleOnce = true
    }

    func spaces() async throws -> ChannelSpacesWire {
        if failSpaces { throw ChatInstallClientError.failed(.gateway) }
        return spacesResult
    }

    func settings(_ scope: ChannelScopeWire) async throws -> ChannelSettingsWire {
        if failSettings { throw ChatInstallClientError.failed(.gateway) }
        return read(scope)
    }

    func set(_ scope: ChannelScopeWire, _ edit: ChannelEdit, expectedRevision: Int?) async throws -> ChannelSettingsWire {
        if failWrites { throw ChatInstallClientError.failed(.gateway) }
        if staleOnce || expectedRevision != revision {
            staleOnce = false
            throw ChatInstallClientError.staleRevision
        }
        writes.append(Write(scope: scope, edit: edit, expected: expectedRevision))
        var fields = stored[scope] ?? ChannelFieldsWire()
        switch edit {
        case .enabled(let value): fields.enabled = value
        case .instructions(let value): fields.instructions = value
        case .model(let value): fields.model = value
        case .skills(let value): fields.skills = value
        case .mode(let value): fields.mode = value
        }
        stored[scope] = fields
        revision += 1
        return read(scope)
    }

    private func read(_ scope: ChannelScopeWire) -> ChannelSettingsWire {
        let own = stored[scope] ?? ChannelFieldsWire()
        var values = ChannelFieldsWire(enabled: true, instructions: "", model: "", skills: [], mode: .mention)
        var effectiveSources: [String: ChannelScopeWire] = [:]
        for field in ChannelField.allCases {
            effectiveSources[field.rawValue] = ChannelScopeWire(level: .builtin, platform: scope.platform)
        }
        for (field, source) in sources { effectiveSources[field] = source }
        if let enabled = own.enabled { values.enabled = enabled; effectiveSources["enabled"] = scope }
        if let mode = own.mode { values.mode = mode; effectiveSources["mode"] = scope }
        if let instructions = own.instructions { values.instructions = instructions; effectiveSources["instructions"] = scope }
        return ChannelSettingsWire(
            scope: scope, settings: own, effective: ChannelEffectiveWire(values: values, sources: effectiveSources), revision: revision
        )
    }
}

@MainActor
struct ChannelSettingsModelTests {
    private let general = ChannelScopeWire.channel(.slack, "T1", "C1")
    private let workspace = ChannelScopeWire.space(.slack, "T1")
    private let defaults = ChannelScopeWire.defaults(.slack)

    @Test func loadShowsSpacesChannelsDotsAndModes() async {
        let model = ChannelSettingsModel(client: FakeChannelClient())
        await model.load()
        #expect(model.phase == .ready)
        #expect(model.platforms == [.slack])
        let channels = model.spaces(for: .slack).first?.channels
        #expect(channels?.map(\.enabled) == [true, false])
        #expect(channels?.first?.mode == .mention)
    }

    @Test func selectingAChannelLoadsItsEffectiveSettings() async {
        let client = FakeChannelClient()
        await client.seed(workspace, ChannelFieldsWire(mode: .free), sources: [:])
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        #expect(model.detail?.scope == general)
        #expect(model.detail?.effective.values.mode == .mention)
    }

    @Test func inheritedFieldsNameTheLevelTheyComeFrom() async {
        let client = FakeChannelClient()
        await client.seed(
            general, ChannelFieldsWire(mode: .free),
            sources: ["model": defaults, "skills": workspace, "mode": general]
        )
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        #expect(model.caption(.model) == .inherited("Defaults"))
        #expect(model.caption(.skills) == .inherited("Titox"))
        #expect(model.caption(.instructions) == .inherited("Built-in"))
        #expect(model.caption(.mode) == .own(.channel))
        #expect(model.caption(.mode)?.isOwn == true)
        #expect(model.canGoBackToDefault(.mode))
        #expect(!model.canGoBackToDefault(.model))
    }

    @Test func aFailedRefreshKeepsTheListAndSaysSo() async {
        let client = FakeChannelClient()
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await client.fail(spaces: true)
        await model.refresh()
        #expect(model.phase == .ready)
        #expect(model.spaces(for: .slack).first?.channels.count == 2)
        #expect(model.notice == .refreshFailed)
        #expect(model.notice?.text == "Couldn't refresh channels")
        await client.fail(spaces: false)
        await model.refresh()
        #expect(model.notice == nil)
    }

    @Test func aFirstLoadThatFailsShowsFailedNotAnEmptyList() async {
        let client = FakeChannelClient()
        await client.fail(spaces: true)
        let model = ChannelSettingsModel(client: client)
        await model.load()
        guard case .failed = model.phase else {
            Issue.record("expected failed phase")
            return
        }
        #expect(model.spaces.isEmpty)
    }

    @Test func aFailedChannelLoadKeepsTheLastKnownSettingsOfThatChannel() async {
        let client = FakeChannelClient()
        await client.seed(general, ChannelFieldsWire(mode: .free), sources: [:])
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        await client.fail(settings: true)
        await model.refresh()
        #expect(model.detail?.settings.mode == .free)
        #expect(model.notice == .loadFailed)
    }

    @Test func aFailedSaveKeepsThePreviousSettings() async {
        let client = FakeChannelClient()
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        await client.fail(writes: true)
        await model.setMode(.free)
        #expect(model.detail?.settings.mode == nil)
        #expect(model.detail?.effective.values.mode == .mention)
        #expect(model.notice == .notSaved)
        #expect(!model.isSaving)
    }

    @Test func aStaleSaveReloadsThenReports() async {
        let client = FakeChannelClient()
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        await client.bumpElsewhere()
        await model.setEnabled(false)
        #expect(model.notice == .changedElsewhere)
        #expect(model.detail?.revision == 2)
        #expect(model.detail?.settings.enabled == nil)
        await model.setEnabled(false)
        #expect(model.detail?.settings.enabled == false)
    }

    @Test func backToDefaultSendsNullForThatFieldOnly() async {
        let client = FakeChannelClient()
        await client.seed(general, ChannelFieldsWire(instructions: "Be brief", mode: .free), sources: [:])
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        await model.backToDefault(.instructions)
        let write = await client.writes.last
        #expect(write?.edit == .instructions(nil))
        #expect(write?.edit.wireValue == .null)
        #expect(model.detail?.settings.instructions == nil)
        #expect(model.detail?.settings.mode == .free)
    }

    @Test func theModeToggleWritesOnlyMode() async {
        let client = FakeChannelClient()
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        await model.setMode(.free)
        let writes = await client.writes
        #expect(writes.count == 1)
        #expect(writes.first?.edit == .mode(.free))
        #expect(writes.first?.edit.field == .mode)
        #expect(model.detail?.settings == ChannelFieldsWire(mode: .free))
        #expect(model.caption(.mode) == .own(.channel))
        #expect(model.spaces(for: .slack).first?.channels.first?.mode == .free)
    }

    @Test func enablingAChannelTurnsItsListDotOn() async {
        let client = FakeChannelClient()
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(.channel(.slack, "T1", "C2"))
        await model.setEnabled(true)
        #expect(model.spaces(for: .slack).first?.channels.last?.enabled == true)
        #expect(model.notice == nil)
    }

    @Test func blankInstructionsGoBackToTheDefaultAndSkillsSplitOnCommas() async {
        let client = FakeChannelClient()
        await client.seed(general, ChannelFieldsWire(instructions: "Old"), sources: [:])
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        await model.setInstructions("   ")
        #expect(await client.writes.last?.edit == .instructions(nil))
        await model.setSkills("github, figure-it-out,, ")
        #expect(await client.writes.last?.edit == .skills(["github", "figure-it-out"]))
    }

    @Test func anUnchangedValueIsNotWritten() async {
        let client = FakeChannelClient()
        await client.seed(general, ChannelFieldsWire(mode: .free), sources: [:])
        let model = ChannelSettingsModel(client: client)
        await model.load()
        await model.select(general)
        await model.setMode(.free)
        await model.backToDefault(.model)
        #expect(await client.writes.isEmpty)
    }

    @Test func spaceAndDefaultsScopesShowTheirOwnTitles() async {
        let model = ChannelSettingsModel(client: FakeChannelClient())
        await model.load()
        #expect(model.title(of: defaults) == "Defaults")
        #expect(model.title(of: workspace) == "Titox")
        #expect(model.title(of: general) == "general")
        #expect(model.subtitle(of: general) == "Slack · Titox")
    }

    @Test func theWireDecodesRawGatewayBodies() throws {
        let body = Data(
            """
            {"scope":{"level":"channel","platform":"discord","space_id":"G1","channel_id":"C9"},
             "settings":{"mode":"free","skills":null},
             "effective":{"values":{"enabled":true,"instructions":"","model":"","skills":[],"mode":"free","audience":"owner"},
              "sources":{"mode":{"level":"channel","platform":"discord","space_id":"G1","channel_id":"C9"},"enabled":{"level":"builtin"}}},
             "revision":4}
            """.utf8)
        let wire = try JSONDecoder().decode(ChannelSettingsWire.self, from: body)
        #expect(wire.settings.mode == .free)
        #expect(wire.settings.skills == nil)
        #expect(wire.effective.sources["enabled"]?.level == .builtin)
        #expect(wire.effective.sources["mode"] == wire.scope)
        #expect(wire.revision == 4)
        let list = Data(
            """
            {"spaces":[{"platform":"slack","space_id":"T1","name":"Titox",
            "channels":[{"id":"C1","name":"general","kind":"text","enabled":true,"mode":"mention"}]}],"revision":2}
            """.utf8)
        let spaces = try JSONDecoder().decode(ChannelSpacesWire.self, from: list)
        #expect(spaces.spaces.first?.channels.first?.mode == .mention)
    }
}
