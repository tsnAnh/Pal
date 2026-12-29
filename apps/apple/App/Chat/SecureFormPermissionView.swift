import PalChat
import PalDesign
import PalProtocol
import SwiftUI

struct PermissionCardWording: Equatable {
    static let lineLimit = 3
    static var allow: String { String(localized: "Allow", table: "PermissionAccess") }

    let kicker: String
    let title: String
    let reason: String
    let lines: [String]
    let allowTitle: String

    @MainActor
    init(request: SecureFormRequest, bot: String, now: Date = Date()) {
        let app = SecureFormWording.serviceName(request)
        let label = SecureFormWording.kindLabel(.permission, bot: bot)
        if let since = request.waiting.filter({ $0.origin != .chat }).map(\.since).min() {
            let style: ChatTimestampCache.Style = Calendar.current.isDate(since, inSameDayAs: now) ? .clock : .separator
            let since = ChatTimestampCache.shared.label(for: since, style: style)
            kicker = String(localized: "Permission to use an app · waiting since \(since)", table: "PermissionAccess")
        } else {
            kicker = label
        }
        title = request.connected
            ? String(localized: "Let \(bot) use \(app)?", table: "PermissionAccess")
            : String(localized: "Connect \(app) for \(bot)?", table: "PermissionAccess")
        var sentences: [String] = []
        if let purpose = request.purpose {
            if let job = request.waiting.first(where: { $0.origin == .cron && $0.name != nil })?.name {
                sentences.append(String(localized: "Scheduled job “\(job)”: \(purpose)", table: "PermissionAccess"))
            } else {
                sentences.append(purpose)
            }
        }
        if !request.connected { sentences.append(String(localized: "\(app) isn’t connected to Pal yet.", table: "PermissionAccess")) }
        reason = sentences.joined(separator: " ")
        lines = Array(request.capabilities.prefix(Self.lineLimit))
        allowTitle = request.connected ? Self.allow : String(localized: "Connect", table: "PermissionAccess")
    }
}

struct SecureFormPermissionView: View {
    let form: SecureFormModel
    let botName: String
    let botProfile: String?
    let answer: @MainActor (ConnectorDecision) async throws -> ConnectorAnswerStatus

    @Environment(\.openBotApps) private var openApps

    private var appName: String { SecureFormWording.serviceName(form.request) }

    var body: some View {
        SecureFormPermissionCard(
            wording: PermissionCardWording(request: form.request, bot: botName),
            service: form.request.service,
            appName: appName,
            phase: form.phase,
            notice: SecureFormWording.permissionNotice(form.phase, bot: botName, app: appName),
            deny: { decide(.deny) },
            allow: { decide(.allow) }
        )
    }

    private func decide(_ decision: ConnectorDecision) {
        Task {
            await form.decide(decision, answer: answer) { openApps(botProfile, $0) }
        }
    }
}

struct SecureFormPermissionCard: View {
    let wording: PermissionCardWording
    let service: String?
    let appName: String
    let phase: SecureFormPhase
    let notice: String?
    let deny: () -> Void
    let allow: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            if !wording.reason.isEmpty { secondary(wording.reason) }
            if let notice {
                secondary(notice).accessibilityIdentifier("secureFormNotice")
            } else {
                capabilities
                if case .error(let message) = phase { errorLine(message) }
                actions
            }
        }
        .clarifySurface()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("secureForm")
    }

    private var header: some View {
        HStack(alignment: .center, spacing: 12) {
            ConnectorServiceTile(service: service, name: appName)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: wording.kicker)
                    .font(.footnote)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
                Text(verbatim: wording.title)
                    .font(.headline.weight(.bold))
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func secondary(_ text: String) -> some View {
        Text(verbatim: text)
            .font(.subheadline)
            .foregroundStyle(Color(theme.palette.textSecondary))
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var capabilities: some View {
        if !wording.lines.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(wording.lines.enumerated()), id: \.offset) { _, line in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        PalIcon("checkmark", ink: .tertiary)
                            .font(.footnote)
                            .accessibilityHidden(true)
                        Text(verbatim: line)
                            .font(.subheadline)
                            .foregroundStyle(Color(theme.palette.textPrimary))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private func errorLine(_ message: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            PalIcon("exclamationmark.triangle", ink: .destructive)
                .font(.footnote)
                .accessibilityHidden(true)
            Text(verbatim: message)
                .font(.footnote)
                .foregroundStyle(Color(theme.palette.destructive))
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("secureFormError")
    }

    private var actions: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) {
                Spacer(minLength: 0)
                denyButton
                allowButton
            }
            VStack(alignment: .trailing, spacing: 8) {
                allowButton
                denyButton
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
        }
    }

    private var denyButton: some View {
        Button(String(localized: "Deny", table: "PermissionAccess"), action: deny)
            .glassButtonStyle()
            .disabled(phase == .sending)
            .accessibilityIdentifier("secureFormCancel")
    }

    private var allowButton: some View {
        Button(action: allow) {
            HStack(spacing: 6) {
                if phase == .sending { ProgressView().controlSize(.small) }
                Text(verbatim: wording.allowTitle)
            }
        }
        .glassButtonStyle(prominent: true)
        .disabled(phase == .sending)
        .accessibilityIdentifier("secureFormSubmit")
    }
}
