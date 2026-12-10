import Combine
import Foundation

enum MessagingChange {
    private static let name = Notification.Name("PalMessagingConnectionChanged")
    private static let botKey = "bot"

    @MainActor
    static func post(botName: String) {
        NotificationCenter.default.post(name: name, object: nil, userInfo: [botKey: botName])
    }

    static func publisher(for botName: String) -> AnyPublisher<Notification, Never> {
        NotificationCenter.default.publisher(for: name)
            .filter { $0.userInfo?[botKey] as? String == botName }
            .eraseToAnyPublisher()
    }
}
