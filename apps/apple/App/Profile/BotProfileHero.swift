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
                ProfileAbout(text: about, font: .subheadline, lineLimit: ProfileMetrics.aboutLineLimit, alignment: .center)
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
