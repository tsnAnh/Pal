import Foundation

public enum BlackBoxText {
    public static func owner(_ text: String) -> String? {
        let content = MessageImages.extract(from: text, role: .user)
        guard content.images.isEmpty, !carriesFile(content.text) else { return nil }
        return content.text
    }

    public static func assistant(_ text: String) -> String {
        MessageImages.extract(from: text, role: .assistant).text
    }

    private static func carriesFile(_ text: String) -> Bool {
        text.split(separator: "\n").contains { $0.trimmingCharacters(in: .whitespaces).hasPrefix("@file:") }
    }
}
