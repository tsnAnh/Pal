import PalAuth
import PalChat

extension ConnectionModel {
    func forgetAccountData() async {
        surfaces.forgetAll()
        ChatImageDecoder.removeAll()
        await MediaPosterCache.shared.removeAll()
    }

    func canChangePassword() async -> Bool {
        await auth.canChangePassword()
    }

    func changePassword(current: String, to new: String) async throws {
        do {
            try await auth.changePassword(current: current, to: new)
        } catch PasswordChangeError.sessionExpired {
            await signOut()
            throw PasswordChangeError.sessionExpired
        } catch SignInError.sessionExpired, SignInError.notSignedIn {
            if await !auth.isSignedIn { await signOut() }
            throw PasswordChangeError.sessionExpired
        }
    }
}
