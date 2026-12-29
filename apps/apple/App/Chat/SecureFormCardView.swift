import PalChat
import PalDesign
import PalProtocol
import SwiftUI

struct SecureFormCardView: View {
    let card: SecureFormCard
    let botName: String
    let botID: String
    let botProfile: String?
    let answer: @MainActor (ConnectorDecision) async throws -> ConnectorAnswerStatus
    let submit: (SecureFormSubmission) async throws -> SecureFormSubmitStatus
    let cancel: () async throws -> SecureFormCancelStatus

    var body: some View {
        ModelHost({ SecureFormModel(request: card.request) }, content: { form in
            if form.kind == .permission {
                SecureFormPermissionView(form: form, botName: botName, botProfile: botProfile, answer: answer)
            } else {
                SecureFormBody(form: form, botName: botName, botID: botID, submit: submit, cancel: cancel)
            }
        })
    }
}

private struct SecureFormBody: View {
    let form: SecureFormModel
    let botName: String
    let botID: String
    let submit: (SecureFormSubmission) async throws -> SecureFormSubmitStatus
    let cancel: () async throws -> SecureFormCancelStatus

    @Environment(\.hermesTheme) private var theme
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openBotComputer) private var openComputer

    private var request: SecureFormRequest { form.request }
    private var title: String { form.kind == .connector && form.showsFields ? SecureFormWording.connectorTitle(request) : request.title }
    private var purpose: String? {
        form.kind == .connector && form.showsFields ? SecureFormWording.connectorFieldsPurpose(request) : request.purpose
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            if let purpose {
                Text(verbatim: purpose)
                    .font(.subheadline)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            if let notice = SecureFormWording.terminalNotice(form.phase, bot: botName) {
                Text(verbatim: notice)
                    .font(.subheadline)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("secureFormNotice")
            } else {
                live
            }
        }
        .clarifySurface()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("secureForm")
        .task(id: form.phase.isTerminal) {
            while !Task.isCancelled, !form.phase.isTerminal {
                try? await Task.sleep(for: .seconds(1))
                form.refresh()
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase != .active { form.enteredBackground() }
        }
        .onDisappear { form.enteredBackground() }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 10) {
            PalIcon(SecureFormWording.icon(form.kind))
                .font(.title3)
                .frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: SecureFormWording.kindLabel(form.kind, bot: botName))
                    .font(.footnote)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
                Text(verbatim: title)
                    .font(.headline.weight(.bold))
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private var live: some View {
        if form.kind == .credential, let site = request.site {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                PalIcon("globe", ink: .secondary)
                    .accessibilityHidden(true)
                Text(verbatim: String(localized: "\(site) · no saved session"))
                    .font(.footnote)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        if form.kind == .takeover { SecureFormTakeoverSteps(steps: request.steps) }
        if form.showsFields {
            fields
            privateNote
        }
        if case .error(let message) = form.phase { errorLine(message) }
        if form.kind == .takeover, form.takeoverStage == .openFailed {
            errorLine(String(localized: "Couldn't open \(botName)'s computer. Check your connection and try again."))
        }
        if form.kind == .takeover { SecureFormTakeoverStatus(form: form, botName: botName) }
        actions
    }

    private var fields: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(form.fields) { field in
                SecureFormFieldRow(form: form, field: field)
            }
        }
        .onSubmit {
            if let submission = form.beginSubmit() { send(submission) }
        }
    }

    private var privateNote: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            PalIcon("lock", ink: .tertiary)
                .font(.footnote)
                .accessibilityHidden(true)
            Text("Stored securely. Never shown in the chat or to the AI.")
                .font(.footnote)
                .foregroundStyle(Color(theme.palette.textTertiary))
                .fixedSize(horizontal: false, vertical: true)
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
        HStack(spacing: 8) {
            Spacer(minLength: 0)
            if showsHandOnly {
                handBackButton
            } else {
                Button("Not now") { decline() }
                    .glassButtonStyle()
                    .disabled(form.isLocked || form.takeoverStage == .opening)
                    .accessibilityIdentifier("secureFormCancel")
                primaryButton
            }
        }
    }

    private var showsHandOnly: Bool {
        if case .inControl = form.takeoverStage { return true }
        return false
    }

    private var handBackButton: some View {
        Button { send(form.beginSubmit()) } label: {
            busyLabel(SecureFormWording.submitTitle(.takeover), busy: form.isLocked)
        }
        .glassButtonStyle(prominent: true)
        .disabled(!form.canSubmit)
        .accessibilityIdentifier("secureFormSubmit")
    }

    @ViewBuilder
    private var primaryButton: some View {
        switch primaryAction {
        case .submit: primary(SecureFormWording.submitTitle(form.kind)) { send(form.beginSubmit()) }
        case .connect: primary(connectTitle) { send(form.showsOffer ? form.connectTapped() : form.beginSubmit()) }
        case .takeOver: primary(takeOverTitle) { takeOver() }
        }
    }

    private enum PrimaryAction {
        case submit
        case connect
        case takeOver
    }

    private var primaryAction: PrimaryAction {
        if form.kind == .connector { return .connect }
        if form.kind == .takeover { return .takeOver }
        return .submit
    }

    private var connectTitle: String {
        if case .error = form.phase, form.showsOffer { return String(localized: "Try again") }
        return SecureFormWording.submitTitle(.connector)
    }

    private var takeOverTitle: String {
        switch form.takeoverStage {
        case .openFailed: String(localized: "Try again")
        case .opening: String(localized: "Opening…")
        case .waiting, .inControl: String(localized: "Take over")
        }
    }

    private func primary(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            busyLabel(title, busy: form.isLocked || form.takeoverStage == .opening)
        }
        .glassButtonStyle(prominent: true)
        .disabled(primaryDisabled)
        .accessibilityIdentifier("secureFormSubmit")
    }

    private var primaryDisabled: Bool {
        if form.isLocked || form.takeoverStage == .opening { return true }
        if form.kind == .connector, form.showsOffer { return !form.phase.acceptsInput }
        if primaryAction == .takeOver { return !form.phase.acceptsInput }
        return !form.canSubmit
    }

    private func busyLabel(_ title: String, busy: Bool) -> some View {
        HStack(spacing: 6) {
            if busy { ProgressView().controlSize(.small) }
            Text(verbatim: busy && form.isLocked ? String(localized: "Sending…") : title)
        }
    }

    private func send(_ submission: SecureFormSubmission?) {
        guard let submission else { return }
        Task {
            do {
                let status = try await submit(submission)
                form.finishSubmit(status)
            } catch {
                form.submitThrew()
            }
        }
    }

    private func decline() {
        guard form.beginCancel() else { return }
        Task {
            do {
                let status = try await cancel()
                form.finishCancel(status)
            } catch {
                form.cancelThrew()
            }
        }
    }

    private func takeOver() {
        form.beginTakeover()
        if openComputer(botID) { form.takeoverOpened() } else { form.takeoverOpenFailed() }
    }
}

private struct SecureFormTakeoverSteps: View {
    let steps: [String]

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(steps.enumerated()), id: \.offset) { index, step in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(verbatim: "\(index + 1).")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Color(theme.palette.textSecondary))
                    Text(verbatim: step)
                        .font(.subheadline)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

private struct SecureFormTakeoverStatus: View {
    let form: SecureFormModel
    let botName: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        switch form.takeoverStage {
        case .waiting:
            row(String(localized: "Waiting for you"), live: false)
        case .opening:
            row(String(localized: "Opening \(botName)'s computer…"), live: false)
        case .inControl:
            let elapsed = SecureFormWording.elapsed(form.takeoverElapsed ?? 0)
            row(String(localized: "You're in control of \(botName)'s computer \(elapsed)"), live: true)
        case .openFailed:
            EmptyView()
        }
    }

    private func row(_ text: String, live: Bool) -> some View {
        HStack(spacing: 8) {
            Circle()
                .fill(Color(live ? theme.palette.workingDot : theme.palette.textTertiary))
                .frame(width: 8, height: 8)
                .accessibilityHidden(true)
            Text(verbatim: text)
                .font(.subheadline)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("secureFormStatus")
    }
}
