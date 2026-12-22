import PalChat
import PalDesign
import SwiftUI

struct ViewerSavedDocument {
    let id: String
    let data: Data
}

private enum DocumentPhase {
    case loading
    case ready(ViewerDocument)
    case failed(String)
}

struct ViewerDocumentStage: View {
    let state: DocumentViewerState
    @Binding var saved: ViewerSavedDocument?
    let openFile: (FileReference) -> Void

    @Environment(\.chatFileActions) private var actions
    @State private var phase = DocumentPhase.loading
    @State private var attempt = 0

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .task(id: attempt) { await load() }
            .accessibilityElement(children: .contain)
            .accessibilityLabel(Text(state.accessibilityName))
            .accessibilityIdentifier("documentViewerContent")
    }

    @ViewBuilder
    private var content: some View {
        switch phase {
        case .loading:
            ViewerDocumentSkeleton()
        case .failed(let message):
            failure(message)
        case .ready(let document):
            ViewerDocumentPage(document: document, route: route)
        }
    }

    private func failure(_ message: String) -> some View {
        VStack(spacing: 10) {
            PalIcon("doc.badge.ellipsis", ink: .secondary).font(.largeTitle)
            Text("This file couldn't be loaded.")
            Text(message).font(.body)
            Button { attempt += 1 } label: {
                Text("Retry")
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 6)
                    .palClearGlass(Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("documentViewerRetry")
        }
        .multilineTextAlignment(.center)
        .foregroundStyle(PalTokens.textSecondary)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityIdentifier("documentViewerFailed")
    }

    private func route(_ url: URL) -> OpenURLAction.Result {
        switch DocumentLink.classify(url, from: state.file, chatFiles: state.chatFiles) {
        case .chatFile(let file):
            openFile(file)
            return .handled
        case .web:
            return .systemAction
        case .sameDocument, .unreachable:
            return .handled
        }
    }

    private func load() async {
        guard let actions else {
            phase = .failed(String(localized: "Files aren't available here."))
            return
        }
        phase = .loading
        saved = nil
        let state = state
        do {
            let data = try await actions.load(state.file)
            let document = await Task.detached(priority: .userInitiated) {
                ViewerDocument(data: data, kind: state.kind, file: state.file, chatFiles: state.chatFiles)
            }.value
            phase = .ready(document)
            saved = ViewerSavedDocument(id: state.file.id, data: data)
        } catch is CancellationError {
        } catch {
            phase = .failed(ImageLoadFailure(describing: error).reason)
        }
    }
}

private struct ViewerDocumentPage: View {
    let document: ViewerDocument
    let route: (URL) -> OpenURLAction.Result

    private static let columnWidth: CGFloat = 680

    var body: some View {
        switch document.body {
        case .empty:
            Text("This file is empty.")
                .foregroundStyle(PalTokens.textSecondary)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityIdentifier("documentViewerEmpty")
        case .markdown(let items):
            markdown(items)
        case .plainText(let chunks):
            plainText(chunks)
        }
    }

    private func markdown(_ items: [MarkdownLayoutItem]) -> some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                    MarkdownItemView(item: item)
                        .equatable()
                        .padding(.top, Self.gap(before: item, after: index > 0 ? items[index - 1] : nil))
                }
                if let note = document.note { ViewerDocumentNote(text: note).padding(.top, 12) }
            }
            .environment(\.markdownTypography, .document)
            .textSelection(.enabled)
            .environment(\.openURL, OpenURLAction(handler: route))
            .frame(maxWidth: Self.columnWidth, alignment: .leading)
            .padding(.horizontal, 20)
            .padding(.bottom, 10)
            .frame(maxWidth: .infinity)
        }
        .accessibilityIdentifier("documentViewerMarkdown")
    }

    private static func gap(before item: MarkdownLayoutItem, after previous: MarkdownLayoutItem?) -> CGFloat {
        guard let previous else { return 0 }
        if case .block(let block) = item, case .heading = block.kind { return 20 }
        if isListBlock(previous) && isListBlock(item) { return 4 }
        return 12
    }

    private static func isListBlock(_ item: MarkdownLayoutItem) -> Bool {
        if case .block(let block) = item { return !block.lists.isEmpty }
        return false
    }

    private func plainText(_ chunks: [DocumentTextChunk]) -> some View {
        ScrollView([.vertical, .horizontal]) {
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(chunks) { chunk in
                    Text(chunk.text)
                        .font(RichCode.font)
                        .foregroundStyle(PalTokens.textPrimary)
                        .fixedSize(horizontal: true, vertical: false)
                }
                if let note = document.note { ViewerDocumentNote(text: note).padding(.top, 8) }
            }
            .textSelection(.enabled)
            .padding(.horizontal, 20)
            .padding(.vertical, 8)
        }
        .accessibilityIdentifier("documentViewerPlainText")
    }
}

private struct ViewerDocumentNote: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(PalTokens.textSecondary)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .background(PalTokens.chipFill, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .accessibilityIdentifier("documentViewerNote")
    }
}

private struct ViewerDocumentSkeleton: View {
    private static let trailing: [CGFloat] = [260, 0, 0, 60, 0, 120, 240, 0, 40]

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(Array(Self.trailing.enumerated()), id: \.offset) { index, trailing in
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(PalTokens.selected)
                    .frame(height: index == 0 ? 22 : 12)
                    .padding(.trailing, trailing)
            }
        }
        .frame(maxWidth: 680, alignment: .leading)
        .padding(.horizontal, 20)
        .padding(.top, 20)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .accessibilityLabel(Text("Loading document"))
        .accessibilityIdentifier("documentViewerLoading")
    }
}
