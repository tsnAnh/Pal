import SwiftUI

struct AppsRequest: Equatable, Hashable {
    var profile: String?
    var focus: String?
}

struct SettingsAppsHost: View {
    let request: AppsRequest

    var body: some View {
        AppsScreen(profile: request.profile, focus: request.focus)
            .id(request)
    }
}
