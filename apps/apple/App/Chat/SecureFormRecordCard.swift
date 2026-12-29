import PalChat
import PalDesign
import PalProtocol
import SwiftUI

struct SecureFormRecordCard: View {
    let record: SecureFormRecord
    let botName: String

    @Environment(\.hermesTheme) private var theme

    static func timeStyle(_ kind: SecureFormKind, at time: Date, now: Date) -> ChatTimestampCache.Style {
        kind == .permission && Calendar.current.isDate(time, inSameDayAs: now) ? .clock : .separator
    }

    private var timeText: String? {
        guard let time = record.time else { return nil }
        let label = ChatTimestampCache.shared.label(for: time, style: Self.timeStyle(record.kind, at: time, now: Date()))
        return record.outcome == .expired ? String(localized: "Expired \(label)") : label
    }

    var body: some View {
        if record.kind == .permission {
            permission
        } else {
            form
        }
    }

    private var permission: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center, spacing: 12) {
                ConnectorServiceTile(service: record.service, name: record.subject)
                VStack(alignment: .leading, spacing: 2) {
                    if let timeText {
                        Text(verbatim: timeText)
                            .font(.footnote)
                            .foregroundStyle(Color(theme.palette.textSecondary))
                    }
                    Text(verbatim: SecureFormWording.recordTitle(record, bot: botName))
                        .font(.headline.weight(.bold))
                        .foregroundStyle(Color(theme.palette.textPrimary))
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            if record.outcome == .denied {
                Text(verbatim: SecureFormWording.recordSubtitle(record, bot: botName))
                    .font(.subheadline)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .clarifySurface()
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("secureFormRecord")
    }

    private var form: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 10) {
                PalIcon(SecureFormWording.recordIcon(record.outcome), ink: record.outcome == .submitted ? .primary : .secondary)
                    .font(.title3)
                    .frame(width: 28)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: SecureFormWording.recordTitle(record, bot: botName))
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
        .clarifySurface()
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("secureFormRecord")
    }
}
