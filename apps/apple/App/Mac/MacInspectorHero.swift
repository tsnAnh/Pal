#if os(macOS)
import PalBotProfile
import PalDesign
import SwiftUI

struct InspectorHero: View {
    let profile: BotProfileModel
    let routines: RoutinesModel
    @Binding var creation: NewRoutineModel?

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                AvatarBadge(diameter: InspectorMetrics.avatar, showsPrimaryBadge: profile.isPrimary, accessibilityIdentifier: "profileAvatarArtwork") {
                    if let spec = profile.spec {
                        BotAvatarView(spec: spec, size: InspectorMetrics.avatar * 1.15)
                    } else {
                        Color.clear
                    }
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(profile.displayName))
                .accessibilityValue(Text(profile.isPrimary ? "Primary bot" : ""))
                .accessibilityIdentifier("profileAvatar")
                VStack(alignment: .leading, spacing: 2) {
                    Text(profile.displayName)
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(PalTokens.textPrimary)
                        .lineLimit(2)
                        .accessibilityAddTraits(.isHeader)
                        .accessibilityIdentifier("profileName")
                    BotStatusLine(activity: profile.activity)
                        .accessibilityElement(children: .combine)
                        .accessibilityIdentifier("profileStatus")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            if let about = profile.about {
                Text(about)
                    .font(.body)
                    .foregroundStyle(PalTokens.textSecondary)
                    .lineLimit(InspectorHero.aboutLineLimit)
                    .fixedSize(horizontal: false, vertical: true)
                    .help(about)
                    .accessibilityLabel(Text(about))
                    .accessibilityIdentifier("profileAbout")
            }
            InspectorActions(profile: profile, routines: routines, creation: $creation)
        }
        .padding(.horizontal, InspectorMetrics.margin)
        .padding(.top, InspectorMetrics.heroTop)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private static let aboutLineLimit = 4
}

private struct InspectorActions: View {
    let profile: BotProfileModel
    let routines: RoutinesModel
    @Binding var creation: NewRoutineModel?

    var body: some View {
        HStack(spacing: 8) {
            Button("Edit") { profile.beginEditing() }
                .glassButtonStyle()
                .disabled(profile.profile == nil)
                .accessibilityIdentifier("profileEditButton")
            Spacer(minLength: 0)
            Menu {
                Button { creation = routines.creationModel() } label: { Label("New Routine…", palIcon: "plus") }
                    .accessibilityIdentifier("routinesNewButton")
                Button { Task { await profile.shareTemplate() } } label: { Label("Share as Template", palIcon: "square.and.arrow.up") }
                    .disabled(profile.isSharing)
                    .accessibilityIdentifier("profileShareButton")
                Divider()
                if !profile.isPrimary {
                    Button { profile.confirmsReplacePrimary = true } label: { Label("Replace Primary Bot…", palIcon: "star") }
                        .accessibilityIdentifier("profileReplacePrimary")
                }
                Button { profile.copyID() } label: { Label("Copy ID", palIcon: "doc.on.doc") }
                    .accessibilityIdentifier("profileCopyID")
            } label: {
                PalIcon("ellipsis", ink: .secondary)
                    .font(.body)
                    .frame(width: 28, height: 28)
                    .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
            .help(String(localized: "More"))
            .accessibilityLabel(Text("More"))
            .accessibilityIdentifier("profileMoreButton")
        }
    }
}
#endif
