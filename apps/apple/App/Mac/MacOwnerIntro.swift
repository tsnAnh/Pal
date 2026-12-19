#if os(macOS)
import AppKit
import Foundation
import Observation
import PalDesign
import PalSettings
import SwiftUI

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

    var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    var canContinue: Bool { !isSaving && !trimmedName.isEmpty }

    var letter: String { trimmedName.first(where: \.isLetter).map { String($0).uppercased() } ?? "" }

    var greeting: String {
        String(localized: "Nice to meet you, \(trimmedName).")
    }

    var photo: CGImage? { draft?.preview }

    func choosePhoto() {
        guard !isSaving, let url = MacOwnerPhotoPicker.chooseImage() else { return }
        photoProblem = nil
        Task {
            guard let image = await MacOwnerPhotoPicker.loadImage(url) else {
                photoProblem = OwnerPhotoCopy.unusable
                return
            }
            step = .crop(OwnerPhotoCropModel(image: image) { [weak self] jpeg in try await self?.adopt(jpeg: jpeg) })
        }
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

struct OwnerIntroSheet: View {
    let model: OwnerIntroModel

    @Environment(\.hermesTheme) private var theme
    @FocusState private var nameFocused: Bool

    var body: some View {
        SheetChrome(
            title: String(localized: "Welcome to Pal"),
            accessibilityIdentifier: "ownerIntro",
            leadingAccessibilityIdentifier: "ownerIntroClose",
            onLeading: model.escape
        ) {
            switch model.step {
            case .form: form
            case .crop(let crop):
                MacOverflowScroll {
                    OwnerPhotoCropStep(model: crop, cancel: model.cancelCrop)
                        .padding(.top, 8)
                        .frame(maxWidth: .infinity)
                }
            case .saved: saved
            }
        }
        .palEscapePolicy(EscapePolicy(blocking: .inFlight, when: model.isSaving))
    }

    private var form: some View {
        VStack(spacing: 0) {
            MacOverflowScroll {
                VStack(alignment: .leading, spacing: 0) {
                    SetupStepBar(step: 2, total: 2, identifier: "ownerIntroStep", maxWidth: .infinity)
                    Text("Step 2 of 2")
                        .font(.caption)
                        .foregroundStyle(PalTokens.textSecondary)
                        .padding(.top, 6)
                        .accessibilityHidden(true)
                    Text("What should your bots call you?")
                        .font(.title.weight(.bold))
                        .foregroundStyle(PalTokens.textPrimary)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 20)
                        .accessibilityAddTraits(.isHeader)
                        .accessibilityIdentifier("ownerIntroTitle")
                    Text("They'll use this name when they talk to you. A photo is optional, and you can change both in Settings.")
                        .font(.body)
                        .foregroundStyle(PalTokens.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 8)
                    caption("Your name").padding(.top, 20)
                    nameField
                    problem(model.saveProblem, identifier: "ownerIntroSaveError")
                    caption("Your picture").padding(.top, 10)
                    HStack(spacing: 12) {
                        InitialAvatar(initial: model.letter, diameter: 44, photo: model.photo)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(Text("Your picture"))
                            .accessibilityIdentifier("ownerIntroAvatar")
                        photoPills
                    }
                    problem(model.photoProblem, identifier: "ownerIntroPhotoError")
                }
                .padding(.horizontal, StepperMetrics.contentMargin)
                .padding(.top, 4)
                .padding(.bottom, 16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            footer
        }
        .task {
            for _ in 0..<10 where !nameFocused {
                nameFocused = true
                try? await Task.sleep(for: .milliseconds(120))
            }
        }
    }

    private var footer: some View {
        HStack(spacing: SetupFooterMetrics.mac.buttonSpacing) {
            SetupQuietButton(title: String(localized: "Not now"), identifier: "ownerIntroNotNow") { model.notNow() }
                .disabled(model.isSaving)
            Spacer(minLength: 0)
            SetupButton(
                title: model.saveProblem == nil ? String(localized: "Continue") : String(localized: "Try again"),
                kind: .primary,
                isBusy: model.isSaving,
                identifier: "ownerIntroContinue"
            ) { Task { await model.save() } }
            .disabled(!model.canContinue)
            .keyboardShortcut(.defaultAction)
        }
        .setupFooter(fillsWidth: false)
        .overlay(alignment: .top) { PalHairline(axis: .horizontal) }
    }

    private func caption(_ title: LocalizedStringKey) -> some View {
        Text(title)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(PalTokens.textSecondary)
            .padding(.bottom, 6)
            .accessibilityHidden(true)
    }

    private func problem(_ message: String?, identifier: String) -> some View {
        Text(message ?? " ")
            .font(.subheadline)
            .foregroundStyle(Color(theme.palette.destructive))
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, minHeight: 18, alignment: .leading)
            .padding(.vertical, 4)
            .opacity(message == nil ? 0 : 1)
            .accessibilityHidden(message == nil)
            .accessibilityIdentifier(identifier)
    }

    private var photoPills: some View {
        HStack(spacing: 8) {
            if model.photo == nil {
                pill("Add photo", icon: "camera", identifier: "ownerIntroAddPhoto", action: model.choosePhoto)
            } else {
                pill("Change photo", icon: "photo", identifier: "ownerIntroChangePhoto", action: model.choosePhoto)
                pill("Remove photo", icon: "trash", identifier: "ownerIntroRemovePhoto", action: model.removePhoto)
            }
        }
    }

    private func pill(_ title: LocalizedStringKey, icon: String, identifier: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, palIcon: icon)
        }
        .glassButtonStyle()
        .buttonBorderShape(.capsule)
        .disabled(model.isSaving)
        .accessibilityIdentifier(identifier)
    }

    private var nameField: some View {
        @Bindable var model = model
        return PalTextField("Your name", text: $model.name)
            .font(.body)
            .foregroundStyle(PalTokens.textPrimary)
            .focused($nameFocused)
            .disabled(model.isSaving)
            .padding(.horizontal, StepFieldMetrics.horizontalPadding)
            .padding(.vertical, StepFieldMetrics.verticalPadding)
            .frame(minHeight: StepFieldMetrics.minHeight)
            .background(PalTokens.control, in: RoundedRectangle(cornerRadius: StepFieldMetrics.radius, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: StepFieldMetrics.radius, style: .continuous)
                    .strokeBorder(nameFocused ? PalTokens.textTertiary : PalTokens.fieldBorder, lineWidth: 1)
            )
            .opacity(model.isSaving ? 0.5 : 1)
            .accessibilityLabel(Text("Your name"))
            .accessibilityIdentifier("ownerIntroNameField")
    }

    private var saved: some View {
        VStack(spacing: 0) {
            Spacer(minLength: 0)
            InitialAvatar(initial: model.letter, diameter: 104, photo: model.photo)
            HStack(spacing: 6) {
                ForEach(OwnerIntroBlob.allCases) { blob in
                    BotAvatarView(spec: blob.spec, size: blob.diameter, mood: .done, animated: false)
                }
            }
            .padding(.top, 14)
            .padding(.bottom, 18)
            Text(model.greeting)
                .font(.title3.weight(.semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .accessibilityIdentifier("ownerIntroGreeting")
            Text("Let's get started.")
                .font(.body)
                .foregroundStyle(PalTokens.textSecondary)
                .padding(.top, 8)
            Spacer(minLength: 0)
            Color.clear.frame(height: 88)
        }
    }
}

private enum OwnerIntroBlob: CaseIterable, Identifiable {
    case pink
    case orange
    case teal

    var id: Self { self }

    var diameter: CGFloat { self == .orange ? 40 : 34 }

    var spec: BotAvatarSpec {
        let (kind, swatchName): (BlobKind, String) = switch self {
        case .pink: (.round, "Pink")
        case .orange: (.round, "Orange")
        case .teal: (.boxy, "Teal")
        }
        let hex = BotLookCatalog.swatches.first { $0.name == swatchName }?.hex ?? BotLookCatalog.tealHex
        return BotAvatarSpec(
            name: "owner-intro-\(hex)",
            meta: BotAvatarMeta(
                shape: BotLookCatalog.shapeString(seed: "owner-intro-\(hex)", kind: kind), color: hex, custom: true, imageKind: .shape
            )
        )
    }
}
#endif
