import PalDesign
import PalReport
import SwiftUI

struct ReportPreviewView: View {
    let model: ReportFormModel
    let center: ReportCenter
    let back: () -> Void

    var body: some View {
        ReportPreviewContent(preview: model.preview, deviceLine: center.deviceLine, back: back)
    }
}

struct ReportPreviewContent: View {
    let preview: ReportPreview?
    let deviceLine: String
    let back: () -> Void

    var body: some View {
        SheetChrome(
            title: ReportCopy.previewTitle, leading: .back, surface: .soft, accessibilityIdentifier: "reportPreview",
            leadingText: String(localized: "Back"), onLeading: back,
            content: {
                ReportScroll {
                    timeline
                    ReportRows(identifier: "reportPreviewFacts") {
                        ReportFactRow(title: String(localized: "Device"), text: deviceLine)
                        ReportFactRow(
                            title: String(localized: "Never sent"),
                            text: String(localized: "Passwords, secrets, attachments, chats with other bots")
                        )
                    }
                }
                .reportBottomBar([ReportAction(title: String(localized: "Done"), identifier: "reportPreviewDone", run: back)])
            }
        )
    }

    @ViewBuilder
    private var timeline: some View {
        ReportCard(identifier: "reportPreviewRows") {
            if let preview {
                if preview.rows.isEmpty {
                    ReportFactRow(title: String(localized: "Nothing recorded yet"), text: String(localized: "Pal keeps the last two minutes of what happened."))
                } else {
                    LazyVStack(spacing: 0) {
                        ForEach(preview.rows) { row in
                            ReportPreviewRow(row: row)
                            if row.id != preview.rows.last?.id {
                                PalHairline(color: PalTokens.hairline).padding(.horizontal, SettingsSurface.rowInset)
                            }
                        }
                    }
                }
            } else {
                ProgressView().frame(maxWidth: .infinity).padding(.vertical, 24)
            }
        }
    }
}

private struct ReportPreviewRow: View {
    let row: ReportPreview.Row

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(row.timeLabel)
                .font(.system(.footnote, design: .monospaced))
                .foregroundStyle(Color(theme.palette.textTertiary))
                .frame(width: 52, alignment: .leading)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(row.text)
                    .font(.system(.footnote, design: .monospaced))
                    .foregroundStyle(Color(row.flagged ? theme.palette.destructive : theme.palette.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                if let chip = row.chip {
                    Text(chip)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .background(Color(theme.palette.chipFill), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                        .fixedSize()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
    }
}
