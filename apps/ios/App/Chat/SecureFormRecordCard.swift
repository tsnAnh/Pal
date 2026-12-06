import PalChat
import PalDesign
import SwiftUI

struct SecureFormRecordCard: View {
    let record: SecureFormRecord
    let botName: String

    @Environment(\.hermesTheme) private var theme

    private var timeText: String? {
        guard let time = record.time else { return nil }
        let label = ChatTimestampCache.shared.label(for: time)
        return record.outcome == .expired ? String(localized: "Expired \(label)") : label
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 10) {
                PalIcon(SecureFormWording.recordIcon(record.outcome), ink: record.outcome == .submitted ? .primary : .secondary)
                    .font(.title3)
                    .frame(width: 28)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: SecureFormWording.recordTitle(record))
                        .font(.headline.weight(.bold))
                        .foregroundStyle(Color(theme.palette.textPrimary))
                        .fixedSize(horizontal: false, vertical: true)
                    Text(verbatim: SecureFormWording.recordSubtitle(record, bot: botName))
                        .font(.footnote)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if let timeText {
                    Text(verbatim: timeText)
                        .font(.footnote)
                        .foregroundStyle(Color(theme.palette.textTertiary))
                }
            }
            ForEach(Array(record.entries.enumerated()), id: \.offset) { _, entry in
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text(verbatim: entry.label)
                        .font(.subheadline)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Text(entry.provided ? "Provided" : "Not sent")
                        .font(.subheadline)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                }
            }
        }
        .clarifySurface(padding: ClarifySettledMetrics.surfacePadding)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("secureFormRecord")
    }
}
