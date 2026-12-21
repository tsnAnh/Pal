import Foundation
import PalProtocol

public struct ChatAudienceChange: Sendable, Hashable {
    public var policy: ChatAudiencePolicy
    public var members: [String]?
    public var includeRestricted: Bool?
    public var memberTurnsPerHour: Int?
    public var fullAccess: [String]?
    public var roleIds: [String]?
    public var channelIds: [String]?
    public var requireMention: Bool?
    public var threads: [ChatDiscordThreadWire]?
    public var expectedRevision: Int

    public init(
        policy: ChatAudiencePolicy, members: [String]? = nil, includeRestricted: Bool? = nil, memberTurnsPerHour: Int? = nil,
        fullAccess: [String]? = nil, roleIds: [String]? = nil, channelIds: [String]? = nil, requireMention: Bool? = nil,
        threads: [ChatDiscordThreadWire]? = nil, expectedRevision: Int
    ) {
        self.policy = policy
        self.members = members
        self.includeRestricted = includeRestricted
        self.memberTurnsPerHour = memberTurnsPerHour
        self.fullAccess = fullAccess
        self.roleIds = roleIds
        self.channelIds = channelIds
        self.requireMention = requireMention
        self.threads = threads
        self.expectedRevision = expectedRevision
    }
}

public protocol ChatMemberClient: Sendable {
    func audience(_ scope: ChatInstallScope) async throws -> ChatAudienceWire
    func setAudience(_ scope: ChatInstallScope, _ change: ChatAudienceChange) async throws -> ChatAudienceWire
    func audienceNames(_ scope: ChatInstallScope) async throws -> ChatAudienceNamesWire
    func approve(_ scope: ChatInstallScope, userId: String, expectedRevision: Int) async throws -> ChatAudienceWire
    func dismiss(_ scope: ChatInstallScope, userId: String) async throws -> ChatAudienceWire
    func people(_ scope: ChatInstallScope, query: String, cursor: String?) async throws -> ChatPeoplePageWire
    func report(_ scope: ChatInstallScope) async throws -> ChatReportDestinationWire
    func setReport(_ scope: ChatInstallScope, _ destination: ChatReportDestinationWire) async throws -> ChatReportDestinationWire
    func leave(_ scope: ChatInstallScope, spaceId: String) async throws -> ChatSpaceLeaveOutcome
    func desk() async throws -> [ChatDeskItemWire]
    func decide(itemId: String, choice: ChatDeskChoice, expectedRevision: Int) async throws -> ChatDeskItemWire
}
