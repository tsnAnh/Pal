import PalDesign
import SwiftUI

struct ReportFormView: View {
    @Bindable var model: ReportFormModel
    let center: ReportCenter

    @State private var previewing = false

    var body: some View {
        #if os(macOS)
        if previewing {
            ReportPreviewView(model: model, center: center, back: { previewing = false })
        } else {
            screen
        }
        #else
        screen.navigationDestination(isPresented: $previewing) {
            ReportPreviewView(model: model, center: center, back: { previewing = false })
                .environment(\.sheetChromeHostedInNavigation, true)
        }
        #endif
    }

    private var screen: some View {
        SheetChrome(
            title: ReportCopy.formTitle, surface: .soft, accessibilityIdentifier: "reportForm", leadingAccessibilityIdentifier: leadingIdentifier,
            leadingText: String(localized: "Cancel"),
            onLeading: { model.cancel() },
            content: {
                ReportScroll { ReportFormBody(model: model, showPreview: { previewing = true }) }
                    .reportBottomBar(actions)
            }
        )
        .palEscapePolicy(EscapePolicy(blocking: .unsavedInput, when: model.phase == .editing && !model.sentence.isEmpty))
    }

    private var leadingIdentifier: String? {
        #if os(iOS)
        "reportCancel"
        #else
        nil
        #endif
    }

    private var actions: [ReportAction] {
        let cancel = ReportAction(title: String(localized: "Cancel"), identifier: "reportCancel", enabled: model.phase == .editing, isCancel: true) {
            model.cancel()
        }
        switch model.phase {
        case .editing:
            return [
                cancel,
                ReportAction(
                    title: String(localized: "Send"), identifier: "reportSend", prominent: true,
                    enabled: !model.sentence.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                ) { Task { await model.send() } },
            ]
        case .sending, .sent:
            return [cancel, ReportAction(title: String(localized: "Sending"), identifier: "reportSend", prominent: true, busy: true) {}]
        case .queuedOffline:
            return [ReportAction(title: String(localized: "Close"), identifier: "reportOfflineClose") { model.cancel() }]
        case .failed:
            return [
                ReportAction(title: String(localized: "Cancel"), identifier: "reportCancel", isCancel: true) { model.cancel() },
                ReportAction(title: String(localized: "Send again"), identifier: "reportRetry", prominent: true) { Task { await model.retry() } },
            ]
        }
    }
}

struct ReportFormBody: View {
    @Bindable var model: ReportFormModel
    let showPreview: () -> Void

    @Environment(\.hermesTheme) private var theme
    @FocusState private var focused: Bool

    private var locked: Bool { model.phase != .editing }

    var body: some View {
        sentence
        notice
        ReportRows(identifier: "reportOptionsCard") {
            if model.startedWithCapture {
                ReportToggleRow(
                    title: ReportCopy.screenshotTitle, caption: ReportCopy.screenshotCaption(chatShown: model.includeChat),
                    isOn: $model.includeScreenshot, identifier: "reportScreenshotToggle",
                    thumbnail: AnyView(ReportThumbnail(data: model.screenshot))
                )
                .disabled(locked)
            }
            ReportToggleRow(
                title: ReportCopy.chatTitle, caption: ReportCopy.chatCaption(chatShown: model.includeChat),
                isOn: $model.includeChat, identifier: "reportChatToggle"
            )
            .disabled(locked)
            ReportLinkRow(
                title: ReportCopy.previewLink, caption: model.preview?.summary.label ?? String(localized: "Preparing"),
                identifier: "reportPreviewLink", action: { focused = false; showPreview() }
            )
        }
    }

    private var sentence: some View {
        ReportCard(identifier: "reportSentenceCard") {
            ZStack(alignment: .topLeading) {
                Text(model.sentence.isEmpty ? " " : model.sentence + " ")
                    .hermesText(.rowTitle)
                    .padding(.top, 8)
                    .padding(.horizontal, 5)
                    .frame(maxWidth: .infinity, minHeight: PlatformVariant.pick(mac: 56, iOS: 80), alignment: .topLeading)
                    .opacity(0)
                    .accessibilityHidden(true)
                if model.sentence.isEmpty {
                    Text(ReportCopy.sentencePlaceholder)
                        .hermesText(.rowTitle)
                        .foregroundStyle(Color(theme.palette.textTertiary))
                        .padding(.top, 8)
                        .padding(.leading, 5)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
                PalTextEditor(text: $model.sentence)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .scrollDisabled(true)
                    .focused($focused)
                    .accessibilityIdentifier("reportSentence")
            }
            .padding(.horizontal, SettingsSurface.rowInset - 5)
            .padding(.vertical, 6)
        }
        .disabled(locked)
    }

    @ViewBuilder
    private var notice: some View {
        switch model.phase {
        case .queuedOffline:
            ReportNote(identifier: "reportOfflineNote", text: ReportCopy.offlineNote)
        case .failed(let reason):
            let failure = ReportCopy.failure(reason)
            ReportNote(identifier: "reportErrorNote", lead: failure.lead, leadIsAlert: true, text: failure.rest)
        default:
            EmptyView()
        }
    }
}
