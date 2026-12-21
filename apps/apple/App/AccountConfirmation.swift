import PalDesign

enum AccountConfirmation: Identifiable {
    case signOut
    case addAccount

    var id: Self { self }

    var title: String {
        switch self {
        case .signOut: String(localized: "Sign out of Pal on this device?")
        case .addAccount: String(localized: "Signing in with another account replaces this one on this device.")
        }
    }

    var confirmTitle: String {
        switch self {
        case .signOut: String(localized: "Sign Out")
        case .addAccount: String(localized: "Continue")
        }
    }

    @MainActor
    func dialog(for connection: ConnectionModel) -> MacDialogContent {
        MacDialogContent(
            title,
            actions: [
                MacDialogAction(confirmTitle, role: .destructive) { Task { await connection.signOut() } },
                MacDialogAction(String(localized: "Cancel"), role: .cancel),
            ]
        )
    }
}
