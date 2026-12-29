import PalBotProfile
import PalDesign
import SwiftUI

struct NewRoutineSheet: View {
    @Bindable var model: NewRoutineModel
    let onClose: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        SheetChrome(
            title: String(localized: "New Routine"),
            accessibilityIdentifier: "newRoutineSheet",
            onLeading: onClose,
            trailing: {
                Button {
                    Task { if await model.save() { onClose() } }
                } label: {
                    HStack(spacing: 6) {
                        if model.isSaving { ProgressView().controlSize(.small) }
                        Text(String(localized: "Save"))
                    }
                }
                .glassButtonStyle(prominent: true)
                .disabled(!model.canSave || model.isSaving)
                .accessibilityIdentifier("newRoutineSave")
            },
            content: {
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        field(String(localized: "Name"), text: $model.title, prompt: String(localized: "Morning brief"), identifier: "newRoutineTitle")
                        SectionCaption(String(localized: "What should it do?"), accessibilityIdentifier: "newRoutinePromptCaption")
                            .padding(.top, PalMetrics.cardGap)
                            .padding(.bottom, PalMetrics.captionToCardGap)
                        promptField
                        SectionCaption(String(localized: "When should it run?"), accessibilityIdentifier: "newRoutineScheduleCaption")
                            .padding(.top, PalMetrics.cardGap)
                            .padding(.bottom, PalMetrics.captionToCardGap)
                        field(String(localized: "Schedule"), text: $model.schedule, prompt: String(localized: "weekdays at 8:30 AM"), identifier: "newRoutineSchedule")
                        previewLine
                            .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset)
                            .padding(.top, 10)
                        if let failure = model.failure {
                            Text(failure)
                                .hermesText(.rowSubtitle)
                                .foregroundStyle(Color(theme.palette.destructive))
                                .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset)
                                .padding(.top, 10)
                                .accessibilityIdentifier("newRoutineFailure")
                        }
                    }
                    .padding(.bottom, 32)
                }
                .scrollDismissesKeyboard(.interactively)
            }
        )
        .palEscapePolicy(EscapePolicy(blocking: .unsavedInput, when: !model.title.isEmpty || !model.prompt.isEmpty || !model.schedule.isEmpty))
    }

    private func field(_ label: String, text: Binding<String>, prompt: String, identifier: String) -> some View {
        PalTextField("", text: text, prompt: Text(prompt))
            .autocapitalization(sentences: identifier != "newRoutineSchedule")
            .autocorrectionDisabled(identifier == "newRoutineSchedule")
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .background(Color(theme.palette.groupedCard), in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
            .padding(.horizontal, PalMetrics.screenMargin)
            .accessibilityLabel(Text(label))
            .accessibilityIdentifier(identifier)
    }

    private var promptField: some View {
        PalTextField("", text: $model.prompt, prompt: Text("Summarize what happened overnight"), axis: .vertical)
            .lineLimit(3...8)
            .padding(.horizontal, PalMetrics.rowInset)
            .padding(.vertical, 14)
            .frame(minHeight: PalMetrics.rowMinimumHeight, alignment: .topLeading)
            .background(Color(theme.palette.groupedCard), in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
            .padding(.horizontal, PalMetrics.screenMargin)
            .accessibilityLabel(Text("Prompt"))
            .accessibilityIdentifier("newRoutinePrompt")
    }

    @ViewBuilder
    private var previewLine: some View {
        switch model.preview {
        case .idle:
            Text("Try “every day at 9am” or “weekdays at 8:30 AM”.")
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
        case .checking:
            ProgressView().controlSize(.small)
        case .accepted(let preview):
            VStack(alignment: .leading, spacing: 4) {
                Text("Accepted as \(preview.acceptedAs)")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .accessibilityIdentifier("newRoutineAcceptedAs")
                if let next = preview.nextRun {
                    Text(DateSentence.nextRun(FormattedLabel.nextRun(next)))
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                }
            }
        case .refused(let message):
            Text(message)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.destructive))
                .accessibilityIdentifier("newRoutineRefused")
        }
    }
}
