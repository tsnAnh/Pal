import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct DiscordSection<Content: View>: View {
    let caption: String
    let footer: String?
    let identifier: String
    @ViewBuilder let content: () -> Content

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SectionCaption(caption, accessibilityIdentifier: "\(identifier)Caption").padding(.horizontal, 4)
            VStack(spacing: 0) { content() }
                .frame(maxWidth: .infinity, alignment: .leading)
                .palGlass(RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous), interactive: false)
            if let footer {
                Text(footer)
                    .hermesText(.footnoteCaption)
                    .foregroundStyle(Color(theme.palette.sectionCaption))
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 4)
                    .accessibilityIdentifier("\(identifier)Footer")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

struct DiscordIDSection: View {
    let access: DiscordAccessModel
    let kind: DiscordAccessKind
    let name: String

    @State private var text = ""
    @State private var rejection: String?

    private var audience: ChatAudienceWire? { access.audience }
    private struct Entry: Identifiable {
        let id: String
        let label: String
    }

    private var entries: [Entry] {
        guard let audience else { return [] }
        let names = Dictionary(audience.members.map { ($0.id, $0.name) }, uniquingKeysWith: { first, _ in first })
        return audience.ids(kind).map { Entry(id: $0, label: names[$0].flatMap { $0.isEmpty ? nil : $0 } ?? $0) }
    }

    private var key: String { kind.rawValue.capitalized }

    private var caption: String {
        switch kind {
        case .person: String(localized: "Who can talk to \(name)")
        case .role: String(localized: "Roles")
        case .channel: String(localized: "Channels")
        }
    }

    private var footer: String {
        switch kind {
        case .person: String(localized: "Anyone else who messages \(name) waits for your OK. Paste a Discord user id to allow someone yourself.")
        case .role: String(localized: "Anyone with one of these roles can chat with \(name). Paste a Discord role id.")
        case .channel: String(localized: "Channels allowed for \(name). Paste a Discord channel id.")
        }
    }

    private var empty: String {
        switch kind {
        case .person: String(localized: "Only you")
        case .role: String(localized: "No roles added")
        case .channel: String(localized: "No channels added")
        }
    }

    var body: some View {
        DiscordSection(caption: caption, footer: footer, identifier: "discordAccess\(key)") {
            if entries.isEmpty {
                Text(empty)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                    .padding(PalMetrics.screenMargin)
                    .frame(maxWidth: .infinity, minHeight: PalMetrics.rowMinimumHeight, alignment: .leading)
                    .accessibilityIdentifier("discordAccess\(key)Empty")
            } else {
                KanbanFlow(spacing: 8) { ForEach(entries) { chip($0.id, $0.label) } }
                    .padding(PalMetrics.screenMargin)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            PalHairline()
            entry
        }
        .disabled(audience == nil || access.isSaving)
    }

    private func chip(_ id: String, _ label: String) -> some View {
        HStack(spacing: 6) {
            if kind == .person { PersonBadge(name: label, size: 22) }
            Text(label).hermesText(.rowSubtitle).foregroundStyle(PalTokens.textPrimary).lineLimit(1)
            Button { Task { await access.remove(kind, id: id) } } label: {
                PalIcon("xmark", ink: .tertiary).font(.system(size: 10, weight: .semibold)).frame(width: 22, height: 22)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text("Remove \(label)"))
            .accessibilityIdentifier("discordAccess\(key)Remove-\(id)")
        }
        .padding(.leading, kind == .person ? 5 : 10)
        .padding(.trailing, 4)
        .padding(.vertical, 4)
        .background(PalTokens.chipFill, in: Capsule())
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("discordAccess\(key)Entry-\(id)")
    }

    private var entry: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                PalGlassTextField(
                    String(localized: "Discord id"), text: $text, prompt: Text("Discord id"), identifier: "discordAccess\(key)Field"
                )
                .onSubmit { submit() }
                Button { submit() } label: { Label("Add", palIcon: "plus") }
                    .glassButtonStyle()
                    .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityIdentifier("discordAccess\(key)Add")
            }
            if let rejection {
                Text(rejection)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("discordAccess\(key)Rejection")
            }
        }
        .padding(PalMetrics.screenMargin)
    }

    private func submit() {
        Task {
            switch await access.add(kind, text: text) {
            case .added:
                text = ""
                rejection = nil
            case .invalid:
                rejection = String(localized: "That isn't a Discord id. It is 17 to 20 digits.")
            case .alreadyThere:
                rejection = String(localized: "That one is already on the list.")
            case .notSaved:
                rejection = nil
            }
        }
    }
}

struct DiscordPendingSection: View {
    let access: DiscordAccessModel
    let name: String

    var body: some View {
        let waiting = access.audience?.pending ?? []
        if !waiting.isEmpty {
            DiscordSection(
                caption: String(localized: "Waiting for your OK"),
                footer: String(localized: "These people messaged \(name). Approve to let them chat, or dismiss to ignore them for a day."),
                identifier: "discordPending"
            ) {
                ForEach(Array(waiting.enumerated()), id: \.element.id) { index, person in
                    if index > 0 { PalHairline() }
                    row(person)
                }
            }
            .disabled(access.isSaving)
        }
    }

    private func row(_ person: ChatPendingAccessWire) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) {
                identity(person).fixedSize(horizontal: true, vertical: false)
                Spacer(minLength: 8)
                buttons(person)
            }
            VStack(alignment: .leading, spacing: 10) {
                identity(person)
                HStack(spacing: 8) {
                    Spacer(minLength: 0)
                    buttons(person)
                }
            }
        }
        .padding(PalMetrics.screenMargin)
        .frame(maxWidth: .infinity, minHeight: PalMetrics.rowMinimumHeight, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("discordPendingPerson-\(person.userId)")
    }

    private func identity(_ person: ChatPendingAccessWire) -> some View {
        HStack(spacing: 12) {
            PersonBadge(name: person.displayName, size: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(person.displayName.isEmpty ? person.userId : person.displayName)
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                Text(person.userId).hermesText(.rowSubtitle).foregroundStyle(PalTokens.textTertiary).lineLimit(1)
            }
        }
    }

    @ViewBuilder
    private func buttons(_ person: ChatPendingAccessWire) -> some View {
        Button("Dismiss") { Task { await access.dismiss(person.userId) } }
            .glassButtonStyle()
            .lineLimit(1)
            .fixedSize()
            .accessibilityIdentifier("discordPendingDismiss-\(person.userId)")
        Button("Approve") { Task { await access.approve(person.userId) } }
            .glassButtonStyle(prominent: true)
            .lineLimit(1)
            .fixedSize()
            .accessibilityIdentifier("discordPendingApprove-\(person.userId)")
    }
}
