import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

extension ChatDiscordThreadWire {
    var displayTitle: String { name.isEmpty ? String(localized: "Unnamed thread") : "#\(name)" }

    var displayParent: String? { parentName.isEmpty ? nil : String(localized: "in #\(parentName)") }
}

struct DiscordThreadsSection: View {
    let access: DiscordAccessModel
    let name: String
    let open: (String) -> Void

    private var threads: [ChatDiscordThreadWire] { access.audience?.threads ?? [] }

    var body: some View {
        SlackGroup(
            caption: String(localized: "Threads"),
            footer: String(localized: "\(name) only talks in these threads. Add one by typing /pal-scope add inside the thread on Discord."),
            identifier: "discordThreads"
        ) {
            if threads.isEmpty {
                Text("No threads yet")
                    .hermesText(.rowTitle)
                    .foregroundStyle(PalTokens.textPrimary)
                    .padding(PalMetrics.screenMargin)
                    .frame(maxWidth: .infinity, minHeight: PalMetrics.rowMinimumHeight, alignment: .leading)
                    .accessibilityIdentifier("discordThreadsEmpty")
            } else {
                ForEach(Array(threads.enumerated()), id: \.element.id) { index, thread in
                    if index > 0 { PalHairline() }
                    row(thread)
                }
            }
        }
    }

    private func row(_ thread: ChatDiscordThreadWire) -> some View {
        SettingsRow.navigate(
            thread.displayTitle, subtitle: thread.displayParent, accessibilityIdentifier: "discordThreadsRow-\(thread.threadId)"
        ) { open(thread.threadId) }
        .lineLimit(1)
        .accessibilityLabel(Text([thread.displayTitle, thread.displayParent].compactMap { $0 }.joined(separator: ", ")))
        .accessibilityHint(Text("Opens this thread's settings"))
    }
}

struct DiscordProblemNotice: View {
    let access: DiscordAccessModel
    let name: String
    let identifier: String

    var body: some View {
        if let problem = access.problem {
            VStack(alignment: .leading, spacing: 8) {
                SlackNotice(text: Self.copy(for: problem, name: name), identifier: identifier)
                if access.failedEdit != nil {
                    Button { Task { await access.retry() } } label: { Label("Retry", palIcon: "arrow.clockwise") }
                        .glassButtonStyle()
                        .disabled(access.isSaving)
                        .accessibilityIdentifier("\(identifier)Retry")
                }
            }
        }
    }

    private static func copy(for problem: DiscordAccessModel.Problem, name: String) -> String {
        switch problem {
        case .offline: String(localized: "Couldn't reach Pal. Check your connection and try again.")
        case .changedElsewhere: String(localized: "This changed on another device, so Pal reloaded it. Try your change again.")
        case .notSaved: String(localized: "That didn't go through, so nothing changed. Try again.")
        case .notDisconnected: String(localized: "Couldn't disconnect \(name) from Discord. Try again.")
        }
    }
}

extension View {
    @ViewBuilder
    func discordThreadPresentation<Destination: View>(
        item: Binding<String?>, @ViewBuilder destination: @escaping (String) -> Destination
    ) -> some View {
        #if os(macOS)
        macSheet(item: item, size: .form, content: destination)
        #else
        navigationDestination(item: item) { destination($0).environment(\.sheetChromeHostedInNavigation, true) }
        #endif
    }
}
