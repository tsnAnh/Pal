import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct SlackFullAccessGroup: View {
    let members: ChatMembersModel

    private var chosen: [ChatAudienceMemberWire] { members.audience?.members ?? [] }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(chosen) { member in
                row(member)
                PalHairline()
            }
            Text("Can use shell, gh and merge as you.")
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textTertiary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(PalMetrics.screenMargin)
                .accessibilityIdentifier("slackAudienceFullAccessCaution")
        }
    }

    private func row(_ member: ChatAudienceMemberWire) -> some View {
        HStack(spacing: 12) {
            PersonBadge(name: member.name, size: 28)
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(member.name).hermesText(.rowTitle).foregroundStyle(PalTokens.textPrimary).lineLimit(1)
                Text("Full access (same as me)").hermesText(.rowSubtitle).foregroundStyle(PalTokens.textTertiary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Toggle(isOn: Binding(
                get: { members.audience?.fullAccess.contains(member.id) ?? false },
                set: { value in Task { await members.setFullAccess(member.id, value) } }
            )) {
                Text("Full access (same as me) for \(member.name)")
            }
            .labelsHidden()
            .disabled(members.isSaving)
            .accessibilityIdentifier("slackAudienceFullAccess-\(member.id)")
        }
        .padding(PalMetrics.screenMargin)
        .frame(minHeight: PalMetrics.rowMinimumHeight)
    }
}
