import Foundation
import Testing

@Suite("Vietnamese stays on the permission screens")
struct PermissionStringsTests {
    private func vietnamese(_ key: String, table: String? = nil) throws -> String {
        let bundle = try #require(Bundle.main.url(forResource: "vi", withExtension: "lproj").flatMap { Bundle(url: $0) })
        return bundle.localizedString(forKey: key, value: nil, table: table)
    }

    @Test(arguments: ["Connect", "Allow", "Deny", "Connected", "Try Again"])
    func aWordOtherScreensShowStaysEnglish(word: String) throws {
        #expect(try vietnamese(word) == word)
    }

    @Test func thePermissionScreensKeepTheirVietnamese() throws {
        #expect(try vietnamese("Connect", table: "PermissionAccess") == "Nối")
        #expect(try vietnamese("Allow", table: "PermissionAccess") == "Cho phép")
        #expect(try vietnamese("Deny", table: "PermissionAccess") == "Từ chối")
        #expect(try vietnamese("Permission to use an app", table: "PermissionAccess") == "Xin quyền dùng app")
    }
}
