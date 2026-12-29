import PalConnect
import PalDesign
import SwiftUI

struct AppsListCard<Content: View>: View {
    @ViewBuilder let content: Content

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: AppsMetrics.listRadius, style: .continuous)
        VStack(spacing: 0) { content }
            .frame(maxWidth: .infinity)
            .background(ConnectMetrics.cardFill(theme), in: shape)
            .overlay(shape.strokeBorder(ConnectMetrics.cardStroke(theme), lineWidth: 1))
            .clipShape(shape)
            .padding(.horizontal, AppsMetrics.margin)
    }
}

struct AppsAppRows: View {
    let entries: [ConnectDeskEntry]
    @Bindable var model: ConnectAppsModel

    private var dividerInset: CGFloat { ConnectMetrics.cardRowInset + ConnectMetrics.tileSize + ConnectMetrics.tileToTextGap }

    var body: some View {
        ConnectRows(entries, dividerInset: dividerInset) { entry in row(entry) }
    }

    private func row(_ entry: ConnectDeskEntry) -> some View {
        let opens = entry.app.opensDetails
        let wholeRow = opens && entry.row.state.showsOpenMark
        return ConnectRow(
            title: entry.row.name, subtitle: entry.row.cardLine, problem: entry.row.hasProblem, identifier: "connectApp-\(entry.app.id)",
            open: opens ? { model.openDetails(entry.app) } : nil, opensWholeRow: wholeRow, inset: ConnectMetrics.cardRowInset,
            icon: { ConnectorLogoTile.row(entry.app) },
            trailing: {
                if wholeRow {
                    ConnectOpenMark(state: entry.row.state)
                } else {
                    ConnectCapsule(
                        state: entry.row.state, identifier: "connectApp-\(entry.app.id)-action", title: entry.app.capsuleTitle,
                        isProminent: entry.app.isOnePassword
                    ) {
                        model.performRowAction(entry.app, state: entry.row.state)
                    }
                }
            }
        )
    }
}

struct AppsSkillRows: View {
    let skills: [InstalledSkill]

    var body: some View {
        VStack(spacing: 0) {
            AppsBlockTitle(title: String(localized: "Skills"), identifier: "connectAppsSection-skills")
            AppsListCard {
                ConnectRows(skills, dividerInset: ConnectMetrics.cardRowInset + ConnectMetrics.tileSize + ConnectMetrics.tileToTextGap) { skill in
                    ConnectRow(
                        title: skill.name, subtitle: skill.category, identifier: "skill-\(skill.id)", inset: ConnectMetrics.cardRowInset,
                        icon: { ConnectGlyphTile() }, trailing: { EmptyView() }
                    )
                }
            }
        }
    }
}

struct AppsResultsList: View {
    let group: ConnectSectionEntries?
    let skills: [InstalledSkill]
    @Bindable var model: ConnectAppsModel

    var body: some View {
        VStack(spacing: 0) {
            if let group, !group.entries.isEmpty {
                AppsBlockTitle(title: group.section.title, identifier: "connectAppsSection-results")
                AppsListCard { AppsAppRows(entries: group.entries, model: model) }
            }
            if !skills.isEmpty { AppsSkillRows(skills: skills) }
        }
    }
}

struct AppsCategoryList: View {
    let group: ConnectSectionEntries
    @Bindable var model: ConnectAppsModel

    var body: some View {
        let expanded = model.isExpanded(group.section)
        let shown = Array(group.entries.prefix(group.section.visibleCount(expanded: expanded)))
        VStack(spacing: 0) {
            AppsBlockTitle(title: group.section.title, identifier: "connectAppsSection-\(group.section.title)") {
                Text(group.section.total == 1 ? String(localized: "1 app") : String(localized: "\(group.section.total) apps"))
                    .font(AppsMetrics.sideFont)
                    .foregroundStyle(PalTokens.textTertiary)
            }
            AppsListCard { AppsAppRows(entries: shown, model: model) }
            if group.section.hasViewAll {
                Button { model.toggleExpanded(group.section) } label: {
                    Text(expanded ? String(localized: "Show fewer") : String(localized: "View all"))
                        .font(AppsMetrics.sideFont)
                        .foregroundStyle(PalTokens.textSecondary)
                        .padding(.vertical, 10)
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("connectAppsViewAll-\(group.section.id)")
            }
        }
    }
}
