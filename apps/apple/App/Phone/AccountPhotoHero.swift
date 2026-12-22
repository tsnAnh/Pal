#if os(iOS)
import PalDesign
import PalSettings
import PhotosUI
import SwiftUI

struct AccountPhotoHero: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    @State private var choosingPhoto = false
    @State private var pickedPhoto: PhotosPickerItem?
    @State private var cropping: OwnerPhotoCropModel?
    @State private var isWorking = false

    private var owner: OwnerProfile { hub.owner }

    var body: some View {
        VStack(spacing: 0) {
            avatar
            Text(connection.accountDisplayName)
                .font(.title2.weight(.bold))
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.center)
                .lineLimit(2)
                .padding(.top, 12)
                .accessibilityIdentifier("accountCurrentRow")
            if !connection.gatewayHost.isEmpty {
                Text(connection.gatewayHost)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .accessibilityIdentifier("accountHost")
            }
            photoButtons.padding(.top, 14)
        }
        .padding(.horizontal, PalMetrics.screenMargin)
        .frame(maxWidth: .infinity)
        .photosPicker(isPresented: $choosingPhoto, selection: $pickedPhoto, matching: .images)
        .onChange(of: pickedPhoto) { _, item in
            guard let item else { return }
            pickedPhoto = nil
            Task { await prepare(item) }
        }
        .sheet(item: $cropping) { model in cropSheet(model) }
    }

    private var avatar: some View {
        InitialAvatar(initial: owner.initial(fallback: connection.userInitial), diameter: 96, photo: owner.photo)
            .overlay {
                if isWorking {
                    Circle().fill(PalTokens.scrim)
                    ProgressView().tint(PalTokens.textPrimary)
                }
            }
            .overlay(alignment: .bottomTrailing) {
                PalIcon("camera.fill", ink: .secondary)
                    .font(.caption2)
                    .frame(width: 26, height: 26)
                    .background(PalTokens.control, in: Circle())
                    .overlay(Circle().strokeBorder(PalTokens.panelBorder, lineWidth: 1))
                    .accessibilityHidden(true)
            }
    }

    private var photoButtons: some View {
        PalGlassContainer(spacing: 8) {
            HStack(spacing: 8) {
                Button(owner.photo == nil ? String(localized: "Add photo") : String(localized: "Change photo")) { choosingPhoto = true }
                    .glassButtonStyle()
                    .disabled(isWorking)
                    .accessibilityIdentifier("accountChangePhotoRow")
                if owner.photo != nil {
                    Button(String(localized: "Remove photo"), action: removePhoto)
                        .glassButtonStyle()
                        .foregroundStyle(PalTokens.textSecondary)
                        .disabled(isWorking)
                        .accessibilityIdentifier("accountRemovePhotoRow")
                }
            }
        }
    }

    private func cropSheet(_ model: OwnerPhotoCropModel) -> some View {
        SheetChrome(
            title: String(localized: "Position your photo"), accessibilityIdentifier: "ownerPhotoCropSheet",
            onLeading: { cropping = nil },
            content: {
                OwnerPhotoCropStep(
                    model: model, showsHeading: false, showsCancel: false, cropHeight: 380,
                    done: { cropping = nil }, cancel: { cropping = nil }
                )
                .padding(.horizontal, PalMetrics.screenMargin)
                .padding(.top, 8)
            }
        )
        .interactiveDismissDisabled(model.isBusy)
    }

    private func prepare(_ item: PhotosPickerItem) async {
        isWorking = true
        defer { isWorking = false }
        let source = try? await item.loadTransferable(type: Data.self)
        let image = await Task.detached(priority: .userInitiated) { source.flatMap { try? OwnerPhotoImage.decode($0) } }.value
        guard let image else {
            hub.message = OwnerPhotoCopy.unusable
            return
        }
        let owner = owner
        cropping = OwnerPhotoCropModel(image: image) { jpeg in try await owner.setPhoto(jpeg) }
    }

    private func removePhoto() {
        isWorking = true
        let owner = owner
        Task {
            defer { isWorking = false }
            do {
                try await owner.setPhoto(nil)
            } catch is CancellationError {
            } catch {
                hub.message = SettingsFailure(error).message
            }
        }
    }
}
#endif
