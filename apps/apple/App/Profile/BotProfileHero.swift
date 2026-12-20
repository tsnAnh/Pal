import PalBotProfile
import PalDesign
import PalRoster
import SwiftUI

struct BotProfileHero: View {
    let model: BotProfileModel

    var body: some View {
        VStack(spacing: 0) {
            AvatarBadge(diameter: ProfileMetrics.avatarDiameter, showsPrimaryBadge: model.isPrimary, accessibilityIdentifier: "profileAvatarArtwork") {
                if let spec = model.spec {
                    BotAvatarView(spec: spec, size: ProfileMetrics.avatarDiameter)
                } else {
                    Color.clear
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(model.displayName))
            .accessibilityValue(Text(model.isPrimary ? "Primary bot" : ""))
            .accessibilityIdentifier("profileAvatar")
            .padding(.top, ProfileMetrics.avatarTop)
            Text(model.displayName)
                .font(.title2.weight(.semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(2)
                .multilineTextAlignment(.center)
                .padding(.top, ProfileMetrics.avatarToName)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("profileName")
            BotStatusLine(activity: model.activity)
                .padding(.top, ProfileMetrics.nameToStatus)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("profileStatus")
            if let about = model.about {
                ProfileAbout(text: about)
                    .padding(.top, ProfileMetrics.statusToAbout)
            }
            Button("Edit") { model.beginEditing() }
                .glassButtonStyle()
                .disabled(model.profile == nil)
                .padding(.top, ProfileMetrics.aboutToEdit)
                .accessibilityIdentifier("profileEditButton")
        }
        .padding(.horizontal, ProfileMetrics.heroMargin)
        .frame(maxWidth: .infinity)
    }
}

private struct ProfileAbout: View {
    let text: String

    @State private var expanded = false
    @State private var clampedHeight: CGFloat = 0
    @State private var fullHeight: CGFloat = 0

    private var truncates: Bool { fullHeight > clampedHeight + 1 }

    var body: some View {
        VStack(spacing: 2) {
            Text(text)
                .font(.subheadline)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
                .lineLimit(expanded ? nil : ProfileMetrics.aboutLineLimit)
                .onGeometryChange(for: CGFloat.self, of: \.size.height) { if !expanded { clampedHeight = $0 } }
                .background(alignment: .top) {
                    Text(text)
                        .font(.subheadline)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                        .hidden()
                        .onGeometryChange(for: CGFloat.self, of: \.size.height) { fullHeight = $0 }
                }
                .accessibilityIdentifier("profileAbout")
            if truncates, !expanded {
                Button("More") { withAnimation(.snappy(duration: 0.2)) { expanded = true } }
                    .font(.subheadline)
                    .foregroundStyle(PalTokens.link)
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("profileAboutMore")
            }
        }
    }
}
