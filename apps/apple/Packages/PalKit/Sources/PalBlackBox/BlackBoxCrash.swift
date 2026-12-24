import Foundation

public struct BlackBoxCrash: Sendable, Equatable, Codable {
    public enum Kind: String, Sendable, Equatable, Codable {
        case crash, freeze, termination, unknown

        public init(from decoder: any Decoder) throws {
            let raw = try decoder.singleValueContainer().decode(String.self)
            self = Kind(rawValue: raw) ?? .unknown
        }
    }

    public struct Cause: Sendable, Equatable, Codable {
        public var signal: String?
        public var machException: String?
        public var exceptionName: String?
        public var reason: String?
        public var reasonLength: Int?
        public var termination: String?

        public init(
            signal: String? = nil, machException: String? = nil, exceptionName: String? = nil,
            reason: String? = nil, reasonLength: Int? = nil, termination: String? = nil
        ) {
            self.signal = signal
            self.machException = machException
            self.exceptionName = exceptionName
            self.reason = reason
            self.reasonLength = reasonLength
            self.termination = termination
        }
    }

    public struct Frame: Sendable, Equatable, Codable {
        public var address: String
        public var image: Int?
        public var offset: String?
        public var symbol: String?

        public init(address: String, image: Int? = nil, offset: String? = nil, symbol: String? = nil) {
            self.address = address
            self.image = image
            self.offset = offset
            self.symbol = symbol
        }
    }

    public struct Thread: Sendable, Equatable, Codable {
        public var index: Int
        public var crashed: Bool
        public var name: String?
        public var frames: [Frame]
        public var framesOmitted: Int?

        public init(index: Int, crashed: Bool, name: String? = nil, frames: [Frame], framesOmitted: Int? = nil) {
            self.index = index
            self.crashed = crashed
            self.name = name
            self.frames = frames
            self.framesOmitted = framesOmitted
        }
    }

    public struct Image: Sendable, Equatable, Codable {
        public var name: String
        public var uuid: String?
        public var base: String

        public init(name: String, uuid: String?, base: String) {
            self.name = name
            self.uuid = uuid
            self.base = base
        }
    }

    public struct Environment: Sendable, Equatable, Codable {
        public var appVersion: String?
        public var appBuild: String?
        public var os: String?
        public var osVersion: String?
        public var machine: String?
        public var foreground: Bool?
        public var secondsSinceLaunch: Double?
        public var memoryFootprintBytes: Int?

        public init(
            appVersion: String? = nil, appBuild: String? = nil, os: String? = nil, osVersion: String? = nil,
            machine: String? = nil, foreground: Bool? = nil, secondsSinceLaunch: Double? = nil, memoryFootprintBytes: Int? = nil
        ) {
            self.appVersion = appVersion
            self.appBuild = appBuild
            self.os = os
            self.osVersion = osVersion
            self.machine = machine
            self.foreground = foreground
            self.secondsSinceLaunch = secondsSinceLaunch
            self.memoryFootprintBytes = memoryFootprintBytes
        }
    }

    public var kind: Kind
    public var occurredAt: Date
    public var freezeMs: Int?
    public var recovered: Bool?
    public var cause: Cause
    public var processStartedAt: Date?
    public var environment: Environment
    public var threadCount: Int
    public var threads: [Thread]
    public var images: [Image]

    public init(
        kind: Kind, occurredAt: Date, freezeMs: Int? = nil, recovered: Bool? = nil, cause: Cause = Cause(),
        environment: Environment = Environment(), processStartedAt: Date? = nil, threadCount: Int = 0, threads: [Thread] = [], images: [Image] = []
    ) {
        self.kind = kind
        self.occurredAt = occurredAt
        self.freezeMs = freezeMs
        self.recovered = recovered
        self.cause = cause
        self.environment = environment
        self.processStartedAt = processStartedAt
        self.threadCount = threadCount
        self.threads = threads
        self.images = images
    }
}
