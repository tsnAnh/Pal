import SwiftUI

final class AppsSetupRequest: Hashable {
    private(set) var isPending = true

    func consume() { isPending = false }

    static func == (lhs: AppsSetupRequest, rhs: AppsSetupRequest) -> Bool { lhs === rhs }

    func hash(into hasher: inout Hasher) { hasher.combine(ObjectIdentifier(self)) }
}

struct AppsRequest: Equatable, Hashable {
    var profile: String?
    var focus: String?
    var setup: AppsSetupRequest?
}

struct SettingsAppsHost: View {
    let request: AppsRequest

    var body: some View {
        AppsScreen(profile: request.profile, focus: request.focus, setup: request.setup)
            .id(request)
    }
}
