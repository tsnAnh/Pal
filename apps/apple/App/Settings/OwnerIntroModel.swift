import CoreGraphics
import Foundation
import Observation
import PalSettings

@MainActor
@Observable
final class OwnerIntroModel {
    enum Step {
        case form
        case crop(OwnerPhotoCropModel)
        case saved
    }

    static let nameLimit = 80
    static let savedGreetingDuration = Duration.milliseconds(1200)

    struct Draft {
        let jpeg: Data
        let preview: CGImage
    }

    var name: String {
        didSet {
            if name.count > Self.nameLimit { name = String(name.prefix(Self.nameLimit)) }
        }
    }

    private(set) var step = Step.form
    private(set) var draft: Draft?
    private(set) var isSaving = false
    private(set) var photoProblem: String?
    private(set) var saveProblem: String?

    @ObservationIgnored private let owner: OwnerProfile
    @ObservationIgnored private let finish: (_ saved: Bool) -> Void

    init(owner: OwnerProfile, suggestedName: String, finish: @escaping (_ saved: Bool) -> Void) {
        self.owner = owner
        self.finish = finish
        name = String(suggestedName.prefix(Self.nameLimit))
    }

    static func suggestedName(fullName: String) -> String {
        fullName.split(whereSeparator: \.isWhitespace).first.map(String.init) ?? ""
    }

    static var deviceSuggestedName: String {
        #if os(macOS)
        suggestedName(fullName: NSFullUserName())
        #else
        ""
        #endif
    }

    var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    var canContinue: Bool { !isSaving && !trimmedName.isEmpty }

    var letter: String { trimmedName.first(where: \.isLetter).map { String($0).uppercased() } ?? "" }

    var greeting: String {
        String(localized: "Nice to meet you, \(trimmedName).")
    }

    var photo: CGImage? { draft?.preview }

    var blocksSwipeDismissal: Bool {
        if isSaving { return true }
        if case .form = step { return false }
        return true
    }

    func photoPicked(_ image: CGImage?) {
        guard !isSaving else { return }
        guard let image else {
            photoProblem = OwnerPhotoCopy.unusable
            return
        }
        photoProblem = nil
        step = .crop(OwnerPhotoCropModel(image: image) { [weak self] jpeg in try await self?.adopt(jpeg: jpeg) })
    }

    func removePhoto() {
        guard !isSaving else { return }
        draft = nil
        photoProblem = nil
    }

    func cancelCrop() {
        step = .form
    }

    func notNow() {
        guard !isSaving else { return }
        finish(false)
    }

    func escape() {
        if case .crop = step { cancelCrop() } else { notNow() }
    }

    func save() async {
        guard canContinue else { return }
        isSaving = true
        saveProblem = nil
        photoProblem = nil
        defer { isSaving = false }
        do {
            try await owner.setName(trimmedName)
            if let draft, !(try await commit(photo: draft)) { return }
        } catch is CancellationError {
            return
        } catch {
            saveProblem = OwnerPhotoCopy.saveFailed
            return
        }
        step = .saved
        try? await Task.sleep(for: Self.savedGreetingDuration)
        finish(true)
    }

    private func commit(photo draft: Draft) async throws -> Bool {
        do {
            try await owner.setPhoto(draft.jpeg)
            return true
        } catch let failure as SettingsFailure {
            guard case .rejected(let code) = failure, code.hasPrefix("photo_") else { throw failure }
            self.draft = nil
            photoProblem = OwnerPhotoCopy.unusable
            return false
        }
    }

    private func adopt(jpeg: Data) async throws {
        let preview = try await Task.detached(priority: .userInitiated) { try OwnerPhotoImage.decode(jpeg) }.value
        draft = Draft(jpeg: jpeg, preview: preview)
        photoProblem = nil
        step = .form
    }
}
