import PalBotProfile
import PalDesign
import SwiftUI

struct RoomMemberCluster: View {
    let room: Room
    let roster: RosterModel
    let size: CGFloat
    let overlap: CGFloat
    let limit: Int

    var body: some View {
        HStack(spacing: -overlap) {
            ForEach(Array(room.members.prefix(limit).enumerated()), id: \.offset) { index, member in
                RoomMemberAvatar(member: member, roster: roster, size: size)
                    .zIndex(Double(limit - index))
            }
        }
        .accessibilityHidden(true)
    }
}
