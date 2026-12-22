import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct DiscordThreadDetail: View {
    let access: DiscordAccessModel
    let threadID: String
    let name: String
    let close: () -> Void

    @State private var confirmsRemove = false

    private var thread: ChatDiscordThreadWire? { access.audience?.threads?.first { $0.threadId == threadID } }

    var body: some View {
        SetupChrome(
            title: thread?.displayTitle ?? "", accessibilityIdentifier: "discordThreadsDetail",
            closeIdentifier: "discordThreadsDetailClose", close: close
        ) {
            ScrollView {
                VStack(alignment: .leading, spacing: PalMetrics.screenMargin) {
                    if let thread {
                        talking(thread)
                        audience(thread)
                        outputs(thread)
                    }
                    DiscordProblemNotice(access: access, name: name, identifier: "discordThreadsProblem")
                    remove
                }
                .frame(maxWidth: 560, alignment: .leading)
                .frame(maxWidth: .infinity)
                .padding(PalMetrics.screenMargin)
            }
            .scrollIndicators(.hidden)
        }
        .onChange(of: thread == nil, initial: true) { _, gone in if gone { close() } }
        .macConfirm(isPresented: $confirmsRemove) {
            MacDialogContent(
                String(localized: "Remove \(thread?.displayTitle ?? String(localized: "this thread"))?"),
                message: removeMessage,
                actions: [
                    MacDialogAction(String(localized: "Cancel"), role: .cancel),
                    MacDialogAction(String(localized: "Remove"), role: .destructive, identifier: "discordThreadsRemoveConfirm") {
                        Task { await access.removeThread(threadID) }
                    },
                ]
            )
        }
    }

    private var removeMessage: String {
        guard let parent = thread?.parentName, !parent.isEmpty else {
            return String(localized: "\(name) stops talking there. If it's the last thread in its channel, \(name) can talk anywhere in that channel again.")
        }
        return String(localized: "\(name) stops talking there. If it's the last thread in #\(parent), \(name) can talk anywhere in #\(parent) again.")
    }

    private func talking(_ thread: ChatDiscordThreadWire) -> some View {
        SlackGroup(
            caption: nil, footer: thread.replies ? nil : String(localized: "\(name) ignores this thread."), identifier: "discordThreadsTalking"
        ) {
            SettingsRow.toggle(String(localized: "Replies"), isOn: flag(\.replies), accessibilityIdentifier: "discordThreadsReplies")
            PalHairline()
            SettingsRow.toggle(
                String(localized: "Only when mentioned"), isOn: flag(\.requireMention), accessibilityIdentifier: "discordThreadsMention"
            )
        }
        .disabled(access.isSaving)
    }

    private func audience(_ thread: ChatDiscordThreadWire) -> some View {
        SlackGroup(
            caption: String(localized: "Who \(name) answers"),
            footer: thread.audience == .everyone ? String(localized: "People you haven't allowed get limited access.") : nil,
            identifier: "discordThreadsAudience"
        ) {
            choice(.owner, icon: "person", title: String(localized: "Only you"), thread)
            PalHairline()
            choice(.allowed, icon: "person.2", title: String(localized: "People you allowed"), thread)
            PalHairline()
            choice(.everyone, icon: "person.3", title: String(localized: "Everyone in the thread"), thread)
        }
        .disabled(access.isSaving)
    }

    private func choice(_ value: ChatDiscordThreadAudience, icon: String, title: String, _ thread: ChatDiscordThreadWire) -> some View {
        SlackChoiceRow(
            icon: icon, title: title, detail: nil, isSelected: thread.audience == value,
            identifier: "discordThreadsAudience-\(value.rawValue)"
        ) {
            guard var next = self.thread, next.audience != value else { return }
            next.audience = value
            Task { await access.update(next) }
        }
    }

    private func outputs(_ thread: ChatDiscordThreadWire) -> some View {
        SlackGroup(
            caption: String(localized: "What \(name) posts"),
            footer: String(localized: "Replies, errors and approval requests always post."),
            identifier: "discordThreadsOutputs"
        ) {
            SettingsRow.toggle(
                String(localized: "Tool progress"), isOn: flag(\.outputs.toolProgress), accessibilityIdentifier: "discordThreadsToolProgress"
            )
            PalHairline()
            SettingsRow.toggle(
                String(localized: "Thinking-out-loud messages"), isOn: flag(\.outputs.interim), accessibilityIdentifier: "discordThreadsInterim"
            )
            PalHairline()
            SettingsRow.toggle(String(localized: "Status updates"), isOn: flag(\.outputs.status), accessibilityIdentifier: "discordThreadsStatus")
            PalHairline()
            SettingsRow.toggle(String(localized: "Warnings"), isOn: flag(\.outputs.warnings), accessibilityIdentifier: "discordThreadsWarnings")
        }
        .disabled(access.isSaving)
    }

    private var remove: some View {
        SlackGroup(caption: nil, footer: nil, identifier: "discordThreadsRemoveSection") {
            SettingsRow.destructive(String(localized: "Remove thread"), accessibilityIdentifier: "discordThreadsRemove") { confirmsRemove = true }
        }
        .disabled(access.isSaving || thread == nil)
    }

    private func flag(_ key: WritableKeyPath<ChatDiscordThreadWire, Bool>) -> Binding<Bool> {
        Binding(
            get: { thread?[keyPath: key] ?? false },
            set: { value in
                guard var next = thread, next[keyPath: key] != value else { return }
                next[keyPath: key] = value
                Task { await access.update(next) }
            }
        )
    }
}
