import PalDesign
import PalSettings
import SwiftUI

struct VaultEntryRow: View {
    let entry: VaultEntry
    let open: () -> Void
    let edit: () -> Void
    let remove: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        #if os(macOS)
        content
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("vaultItem-\(entry.id)")
        #else
        if entry.isRemovable {
            Button(action: open) { content }
                .buttonStyle(.plain)
                .accessibilityIdentifier("vaultItem-\(entry.id)")
        } else {
            content
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("vaultItem-\(entry.id)")
        }
        #endif
    }

    private var content: some View {
        HStack(spacing: 12) {
            PalIconTile(entry.kind.symbolName, size: tileSize)
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(entry.title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(titleLines)
                if let subtitle = entry.subtitle {
                    Text(subtitle)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            trailing
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, SettingsSurface.rowVerticalPadding)
        .frame(minHeight: PalMetrics.rowMinimumHeight)
        .contentShape(Rectangle())
    }

    @ViewBuilder
    private var trailing: some View {
        #if os(macOS)
        HStack(spacing: 6) {
            if entry.isEditable {
                Button("Edit", action: edit)
                    .glassButtonStyle()
                    .accessibilityIdentifier("vaultEditButton-\(entry.id)")
            }
            if entry.isRemovable {
                Button("Remove", action: remove)
                    .glassButtonStyle()
                    .accessibilityIdentifier("vaultRemove-\(entry.id)")
            }
        }
        #else
        if entry.isRemovable {
            PalIcon("chevron.right", ink: .tertiary)
                .font(.subheadline)
                .accessibilityHidden(true)
        }
        #endif
    }

    private var tileSize: CGFloat {
        #if os(macOS)
        28
        #else
        34
        #endif
    }

    private var titleLines: Int {
        #if os(macOS)
        1
        #else
        2
        #endif
    }
}
