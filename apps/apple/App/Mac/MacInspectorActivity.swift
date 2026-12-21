#if os(macOS)
import PalBotProfile
import PalConnect
import PalDesign
import PalDiagnostics
import SwiftUI

struct InspectorActivity: View {
    let botName: String
    let router: AppRouter
    let profile: BotProfileModel
    let routines: RoutinesModel
    let suggestions: ConnectedServicesModel
    @Binding var creation: NewRoutineModel?

    var body: some View {
        VStack(spacing: 0) {
            if suggestions.hasExpiredSignIn {
                InspectorAppsSection(profile: profile, suggestions: suggestions, router: router, first: true)
                InspectorRoutinesSection(routines: routines, creation: $creation, first: false)
            } else {
                InspectorRoutinesSection(routines: routines, creation: $creation, first: true)
                InspectorAppsSection(profile: profile, suggestions: suggestions, router: router, first: false)
            }
            InspectorSection(title: String(localized: "Model"), identifier: "inspectorModel") {
                InspectorLinkRow(identifier: "profileModelRow", router: router, route: .botModel(botName: botName)) {
                    InspectorRowIcon("cpu")
                    InspectorRowText(title: String(localized: "Model, effort and backups"), subtitle: profile.profile?.model)
                    InspectorChevron()
                }
            }
            InspectorMessagingSection(botName: botName, router: router, profile: profile)
            InspectorSection(title: String(localized: "Configure bot"), identifier: "inspectorConfigure") {
                InspectorLinkRow(identifier: "profileComputerRow", router: router, route: .computer(botName: botName)) {
                    InspectorRowIcon("display")
                    InspectorRowText(title: String(localized: "Bot's computer"), subtitle: profile.computer?.text)
                    InspectorChevron()
                }
                InspectorLinkRow(identifier: "profileKeysRow", router: router, route: .botKeys(botName: botName)) {
                    InspectorRowIcon("key")
                    InspectorRowText(title: String(localized: "Keys"))
                    InspectorChevron()
                }
                InspectorLinkRow(identifier: "profileVaultRow", router: router, route: .botVault(botName: botName)) {
                    InspectorRowIcon("lock")
                    InspectorRowText(title: String(localized: "Vault"))
                    InspectorChevron()
                }
                InspectorLinkRow(identifier: "profileRoutinesRow", router: router, route: .routines(botName: botName)) {
                    InspectorRowIcon("clock")
                    InspectorRowText(title: String(localized: "Routines"), subtitle: profile.routinesText)
                    InspectorChevron()
                }
            }
            InspectorNotificationsSection(profile: profile)
            InspectorUpworkSection(profile: profile, suggestions: suggestions)
        }
    }
}

private struct InspectorMessagingSection: View {
    let botName: String
    let router: AppRouter
    let profile: BotProfileModel

    var body: some View {
        InspectorSection(title: String(localized: "Messaging"), identifier: "inspectorMessaging") {
            InspectorMessagingRow(provider: .slack, botName: botName, router: router, profile: profile)
            InspectorMessagingRow(provider: .discord, botName: botName, router: router, profile: profile)
            InspectorLinkRow(identifier: "profileTelegramRow", router: router, route: .telegram(botName: botName)) {
                InspectorRowIcon("paperplane")
                InspectorRowText(title: String(localized: "Connect Telegram"))
                InspectorChevron()
            }
            InspectorLinkRow(identifier: "profileChannelsRow", router: router, route: .channels(botName: botName)) {
                InspectorRowIcon("number")
                InspectorRowText(title: String(localized: "Channels"))
                InspectorChevron()
            }
            InspectorLinkRow(identifier: "profileMessagingRow", router: router, route: .messagingSettings(botName: botName)) {
                InspectorRowIcon("text.bubble")
                InspectorRowText(title: String(localized: "Messaging settings"))
                InspectorChevron()
            }
        }
        .onAppear { Task { await profile.refreshMessaging() } }
    }
}

private struct InspectorMessagingRow: View {
    let provider: MessagingProvider
    let botName: String
    let router: AppRouter
    let profile: BotProfileModel

    private var status: MessagingStatus { profile.messaging[provider] }
    private var route: AppRoute { provider == .slack ? .slack(botName: botName) : .discord(botName: botName) }

    var body: some View {
        InspectorRow(identifier: "profile\(provider.rowIdentifierName)Row", action: tap, content: { rowContent })
    }

    private func tap() {
        Task { await profile.tapMessaging(provider) { router.push(route) } }
    }

    @ViewBuilder
    private var rowContent: some View {
        if provider == .slack {
            SlackMark(style: .mono(PalTokens.textSecondary)).frame(width: 14, height: 14).frame(width: InspectorRowIcon.width)
        } else {
            InspectorRowIcon("bubble.left.and.bubble.right")
        }
        VStack(alignment: .leading, spacing: 1) {
            Text(provider.rowTitle(status)).font(.body).foregroundStyle(PalTokens.textPrimary)
            ProfileMessagingValue(provider: provider, status: status).font(.subheadline)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        InspectorChevron()
    }
}

private struct InspectorNotificationsSection: View {
    let profile: BotProfileModel

    var body: some View {
        InspectorSection(title: String(localized: "Notifications"), identifier: "inspectorNotifications") {
            InspectorRow(identifier: "profileNotificationsRow", action: nil) {
                Text("Notify me when this Bot is done").font(.body).foregroundStyle(PalTokens.textPrimary)
                Spacer(minLength: 8)
                Toggle("Notifications", isOn: Binding(get: { profile.notificationsOn }, set: { profile.setNotifications($0) }))
                    .labelsHidden()
                    .palSwitch()
                    .accessibilityIdentifier("profileNotificationsToggle")
            }
        }
    }
}

private struct InspectorUpworkSection: View {
    let profile: BotProfileModel
    let suggestions: ConnectedServicesModel

    @Environment(ActionAutoApprove.self) private var autoApprove

    var body: some View {
        let sessionID = profile.row?.conversationID
        let caption = autoApprove.didFail(sessionID)
            ? String(localized: "Couldn't change this. Try again.")
            : String(localized: "Off by default. Applies to this chat only.")
        if autoApprove.showsSwitch(sessionID: sessionID, upworkConnected: suggestions.services.isConnected(.upwork)) {
            InspectorSection(title: String(localized: "Upwork"), identifier: "inspectorUpwork") {
                InspectorRow(identifier: "autoApproveRow", action: nil) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text("Approve Upwork actions automatically in this chat").font(.body).foregroundStyle(PalTokens.textPrimary)
                        Text(caption)
                            .font(.subheadline)
                            .foregroundStyle(PalTokens.textSecondary)
                    }
                    Spacer(minLength: 8)
                    Toggle("Approve Upwork actions automatically in this chat", isOn: Binding(
                        get: { autoApprove.entry(sessionID)?.enabled ?? false },
                        set: { value in Task { await autoApprove.setEnabled(value, sessionID: sessionID) } }
                    ))
                    .labelsHidden()
                    .palSwitch()
                    .disabled(autoApprove.isPending(sessionID))
                    .accessibilityIdentifier("autoApproveToggle")
                }
            }
        }
    }
}

private struct InspectorRoutinesSection: View {
    let routines: RoutinesModel
    @Binding var creation: NewRoutineModel?

    var first = true

    var body: some View {
        InspectorSection(title: String(localized: "Upcoming"), identifier: "inspectorRoutines", first: first) {
            routinesList
        }
    }

    @ViewBuilder
    private var routinesList: some View {
        switch routines.phase {
        case .loading:
            DelayedProgressView().controlSize(.small).frame(maxWidth: .infinity).padding(.vertical, 14)
        case .failed:
            InspectorRow(identifier: "routinesFailed", action: { Task { await routines.load() } }, content: {
                Text("Couldn't load routines. Try again.").font(.subheadline).foregroundStyle(PalTokens.textSecondary)
                Spacer(minLength: 0)
            })
        case .ready where routines.routines.isEmpty:
            InspectorRow(identifier: "routinesEmpty", action: { creation = routines.creationModel() }, content: {
                Text("No routines yet. Add one").font(.subheadline).foregroundStyle(PalTokens.textSecondary)
                Spacer(minLength: 0)
            })
        case .ready:
            VStack(spacing: 0) {
                ForEach(routines.routines) { routine in
                    InspectorRoutineRow(
                        routine: routine,
                        setEnabled: { enabled in Task { await routines.setEnabled(enabled, for: routine) } },
                        remove: { routines.pendingRemoval = routine }
                    )
                    .equatable()
                }
            }
        }
    }
}

private struct InspectorRoutineRow: View, Equatable {
    let routine: Routine
    let setEnabled: (Bool) -> Void
    let remove: () -> Void

    nonisolated static func == (lhs: InspectorRoutineRow, rhs: InspectorRoutineRow) -> Bool {
        lhs.routine == rhs.routine
    }

    var body: some View {
        let _ = PalPerf.event("inspector.routine-row.body") // swiftlint:disable:this redundant_discardable_let
        InspectorRow(identifier: "routine-\(routine.id)", action: nil) {
            InspectorRowIcon("clock")
            VStack(alignment: .leading, spacing: 1) {
                Text(routine.title).font(.body).foregroundStyle(PalTokens.textPrimary).lineLimit(1)
                Text(routine.caption()).font(.subheadline).foregroundStyle(PalTokens.textSecondary).lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Toggle(routine.title, isOn: Binding(get: { routine.isEnabled }, set: setEnabled))
                .labelsHidden()
                .palSwitch()
                .accessibilityLabel(Text(routine.title))
                .accessibilityIdentifier("routineToggle-\(routine.id)")
        }
        .contextMenu {
            Button(role: .destructive, action: remove) { Label("Delete", palIcon: "trash") }
                .accessibilityIdentifier("routineDelete-\(routine.id)")
        }
    }
}

extension InspectorSection where Accessory == EmptyView {
    init(title: String, identifier: String, first: Bool = false, @ViewBuilder content: () -> Content) {
        self.init(title: title, identifier: identifier, first: first, accessory: { EmptyView() }, content: content)
    }
}

struct InspectorSection<Accessory: View, Content: View>: View {
    let title: String
    let identifier: String
    var first = false
    @ViewBuilder let accessory: Accessory
    @ViewBuilder let content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(title)
                    .font(.subheadline)
                    .foregroundStyle(PalTokens.textSecondary)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                accessory
            }
            VStack(spacing: 0) {
                Group(subviews: content) { rows in
                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                        if index > 0 { PalHairline().padding(.leading, 12) }
                        row
                    }
                }
            }
            .frame(maxWidth: .infinity)
            .background(PalTokens.elevated, in: shape)
            .overlay(shape.strokeBorder(PalTokens.hairline))
            .clipShape(shape)
        }
        .padding(.top, first ? 12 : 20)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

struct InspectorRowIcon: View {
    static let width: CGFloat = 18

    let name: String

    init(_ name: String) {
        self.name = name
    }

    var body: some View {
        PalIcon(name, ink: .secondary).font(.body).frame(width: Self.width).accessibilityHidden(true)
    }
}

struct InspectorRowText: View {
    let title: String
    var subtitle: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title).font(.body).foregroundStyle(PalTokens.textPrimary)
            if let subtitle, !subtitle.isEmpty {
                Text(subtitle).font(.subheadline).foregroundStyle(PalTokens.textSecondary).lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct InspectorChevron: View {
    var body: some View {
        PalIcon("chevron.right", ink: .tertiary).font(.caption.weight(.semibold)).accessibilityHidden(true)
    }
}

struct InspectorLinkRow<Content: View>: View {
    let identifier: String
    let router: AppRouter
    let route: AppRoute
    @ViewBuilder let content: Content

    var body: some View {
        InspectorRow(identifier: identifier, action: { router.push(route) }, content: { content })
    }
}

struct InspectorRow<Content: View>: View {
    let identifier: String
    let action: (() -> Void)?
    @ViewBuilder let content: Content

    var body: some View {
        if let action {
            Button(action: action) { row }
                .buttonStyle(.plain)
                .accessibilityIdentifier(identifier)
        } else {
            row.accessibilityElement(children: .contain).accessibilityIdentifier(identifier)
        }
    }

    private var row: some View {
        HStack(spacing: 8) { content }
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .frame(minHeight: 32)
            .contentShape(Rectangle())
    }
}
#endif
