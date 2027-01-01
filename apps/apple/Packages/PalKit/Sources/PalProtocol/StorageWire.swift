import Foundation

extension SettingsWire {
    public struct StorageType: Codable, Sendable, Equatable, Identifiable {
        public var key: String
        public var title: String
        public var kind: String
        public var bytes: Int64
        public var whyKept: String
        public var canClean: Bool

        public var id: String { key }
    }

    public struct StorageBot: Codable, Sendable, Equatable, Identifiable {
        public var profile: String
        public var bytes: Int64
        public var limitBytes: Int64
        public var overLimit: Bool
        public var measured: Bool
        public var types: [StorageType]

        public var id: String { profile }
    }

    public struct StorageUsage: Codable, Sendable, Equatable {
        public var level: String
        public var mode: String
        public var freeBytes: Int64
        public var totalBytes: Int64
        public var usedBytes: Int64
        public var budgetBytes: Int64
        public var measured: Bool
        public var cleaning: Bool
        public var lastCleanBytes: Int64
        public var lastCleanAt: Double?
        public var bots: [StorageBot]
        public var shared: [StorageType]
        public var otherApps: [StorageType]
    }

    public struct StorageCleanItem: Decodable, Sendable, Equatable {
        public var title: String
        public var bytes: Int64
    }

    public struct StorageCleanPreview: Decodable, Sendable, Equatable {
        public var bytes: Int64
        public var items: [StorageCleanItem]
    }

    public struct StorageCleanStarted: Decodable, Sendable, Equatable {
        public var started: Bool
    }
}
