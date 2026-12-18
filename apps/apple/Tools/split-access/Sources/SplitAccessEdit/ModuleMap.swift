import Foundation

public struct ModuleMap: Decodable, Sendable {
    public let appModule: String
    public let modules: [String: String]

    enum CodingKeys: String, CodingKey {
        case appModule = "app_module"
        case modules
    }

    public init(appModule: String, modules: [String: String]) {
        self.appModule = appModule
        self.modules = modules
    }

    public func module(of file: String) -> String {
        modules[file] ?? appModule
    }

    public var managedModules: Set<String> {
        Set(modules.values).subtracting([appModule])
    }

    public static func decode(_ data: Data) throws -> ModuleMap {
        try JSONDecoder().decode(ModuleMap.self, from: data)
    }
}
