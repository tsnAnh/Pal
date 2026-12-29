import PalConnect
import PalDesign
import SwiftUI

struct ConnectorAccessCard: View {
    let parent: ConnectAppsModel

    @LazyState private var model: ConnectorGrantsModel
    @Environment(AppsDependencies.self) private var dependencies

    init(parent: ConnectAppsModel, connector: String) {
        self.parent = parent
        _model = LazyState { ConnectorGrantsModel(service: parent.access, connector: connector) }
    }

    init(parent: ConnectAppsModel, connector: String, service: ConnectorAccessService) {
        self.parent = parent
        _model = LazyState { ConnectorGrantsModel(service: service, connector: connector) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let grants = model.grants {
                section(grants)
            } else if model.loadFailed {
                loadFailure
            }
        }
        .task { await model.load() }
    }

    private var loadFailure: some View {
        ConnectorDetailsSection(title: String(localized: "Bots that can use it", table: "PermissionAccess"), identifier: "connectorDetailsAccess") {
            loadFailureLines
        }
    }

    @ViewBuilder
    private var loadFailureLines: some View {
        ConnectorDetailsFootnote(text: String(localized: "Couldn't load your bots.", table: "PermissionAccess"), identifier: "connectorDetailsAccessLoadFailed")
        Button(String(localized: "Try Again", table: "PermissionAccess")) { Task { await model.load() } }
            .glassButtonStyle()
            .padding(.horizontal, ConnectMetrics.cardRowInset)
            .accessibilityIdentifier("connectorDetailsAccessRetry")
    }

    private func section(_ grants: ConnectorAccessGrants) -> some View {
        ConnectorDetailsSection(title: String(localized: "Bots that can use it", table: "PermissionAccess"), identifier: "connectorDetailsAccess") {
            ConnectorDetailsCard {
                ForEach(Array(model.shownBots.enumerated()), id: \.element.id) { index, grant in
                    if index > 0 { ConnectorDetailsDivider() }
                    row(grant)
                }
                if model.hidesBots {
                    ConnectorDetailsDivider()
                    seeAll
                }
            }
            if !grants.readable {
                ConnectorDetailsFootnote(text: ConnectorAccessCopy.unreadable, identifier: "connectorDetailsAccessUnreadable")
            }
            if model.loadFailed { loadFailureLines }
            if model.saveFailed {
                ConnectorDetailsFootnote(text: ConnectorAccessCopy.saveFailed, identifier: "connectorDetailsAccessFailed")
            }
        }
    }

    private func row(_ grant: ConnectorAccessGrant) -> some View {
        HStack(spacing: SettingsRowMetrics.spacing) {
            ConnectorBotLabel(name: grant.name, spec: dependencies.roster.bot(named: grant.bot)?.spec)
            Toggle(grant.name, isOn: Binding(get: { grant.allowed }, set: { set($0, bot: grant.bot) }))
                .labelsHidden()
                .toggleStyle(.switch)
                .disabled(model.saving.contains(grant.bot))
                .accessibilityIdentifier("connectorDetailsAccess-\(grant.bot)")
        }
        .padding(.horizontal, ConnectMetrics.cardRowInset)
        .padding(.vertical, 8)
        .frame(minHeight: ConnectMetrics.infoRowMinHeight)
    }

    private var seeAll: some View {
        Button { model.showsAll = true } label: {
            HStack {
                Text("See all bots", tableName: "PermissionAccess")
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                Spacer(minLength: 0)
                PalIcon("chevron.right", ink: .tertiary).font(.footnote.weight(.semibold))
            }
            .padding(.horizontal, ConnectMetrics.cardRowInset)
            .frame(minHeight: ConnectMetrics.infoRowMinHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("connectorDetailsAccessSeeAll")
    }

    private func set(_ allowed: Bool, bot: String) {
        Task { await parent.setAccess(allowed, bot: bot, in: model) }
    }
}
