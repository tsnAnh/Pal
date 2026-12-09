import PalChat
import PalDesign
import SwiftUI

extension FileMentionKind {
    var symbol: String {
        switch self {
        case .document: "doc"
        case .image: "photo"
        case .code: "chevron.left.forwardslash.chevron.right"
        case .folder: "folder"
        }
    }
}

enum FileMentionBody {
    private static let scheme = "pal-file"

    static func attributed(_ body: String, mentions: [FileMention], missing: Set<String> = []) -> AttributedString {
        guard !mentions.isEmpty else { return AttributedString(body) }
        var result = AttributedString()
        var cursor = body.startIndex
        for mention in mentions {
            result += AttributedString(String(body[cursor..<mention.range.lowerBound]))
            var label = AttributedString(mention.name)
            let isMissing = missing.contains(mention.path)
            label.fileMention = InlineFileMention(name: mention.name, path: mention.path, symbol: mention.kind.symbol, isMissing: isMissing)
            if !isMissing { label.link = url(forPath: mention.path) }
            result += label
            cursor = mention.range.upperBound
        }
        return result + AttributedString(String(body[cursor...]))
    }

    static func spoken(_ body: String, mentions: [FileMention]) -> String {
        var result = body
        for mention in mentions.reversed() { result.replaceSubrange(mention.range, with: mention.name) }
        return result
    }

    static func url(forPath path: String) -> URL? {
        var components = URLComponents()
        components.scheme = scheme
        components.host = "open"
        components.queryItems = [URLQueryItem(name: "path", value: path)]
        return components.url
    }

    static func path(from url: URL) -> String? {
        guard url.scheme == scheme else { return nil }
        return URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "path" }?.value
    }
}

struct MentionedText: View {
    let text: String
    let mentions: [FileMention]
    let highlight: String
    let isCurrentMatch: Bool
    var foreground: Color?

    @Environment(\.chatFileActions) private var actions
    @Environment(\.chatFileOpener) private var opener
    @Environment(\.openURL) private var outerOpenURL
    @State private var missing: Set<String> = []

    private var paths: [String] { mentions.filter { $0.kind != .folder }.map(\.path) }

    var body: some View {
        InlineText(
            text: FileMentionBody.attributed(text, mentions: mentions, missing: missing),
            highlight: highlight, isCurrentMatch: isCurrentMatch, foreground: foreground
        )
        .help(mentions.map(\.path).joined(separator: "\n"))
        .environment(\.openURL, OpenURLAction { url in
            guard let path = FileMentionBody.path(from: url) else {
                outerOpenURL(url)
                return .handled
            }
            opener?(FileReference(path: path, directive: ""))
            return .handled
        })
        .task(id: paths) {
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            missing = await unavailable(among: paths)
        }
    }

    private func unavailable(among paths: [String]) async -> Set<String> {
        guard let check = actions?.check else { return [] }
        return await withTaskGroup(of: String?.self) { group in
            for path in Set(paths) {
                group.addTask {
                    let availability = try? await check(FileReference(path: path, directive: ""))
                    return availability == .unavailable ? path : nil
                }
            }
            var gone: Set<String> = []
            for await path in group { if let path { gone.insert(path) } }
            return gone
        }
    }
}

struct UserBodyText: View {
    let parts: UserMessageParts
    let highlight: String
    let isCurrentMatch: Bool
    let foreground: Color

    var body: some View {
        if parts.mentions.isEmpty {
            InlineText(text: parts.attributedBody, highlight: highlight, isCurrentMatch: isCurrentMatch, foreground: foreground)
        } else {
            MentionedText(text: parts.body, mentions: parts.mentions, highlight: highlight, isCurrentMatch: isCurrentMatch, foreground: foreground)
        }
    }
}

struct ComposerFileMentions: View {
    let draft: String
    let isPickingLast: Bool

    private var line: String {
        let lastEnd = draft.endIndex
        return FileMentions.find(in: draft)
            .filter { !(isPickingLast && $0.range.upperBound == lastEnd) }
            .map { String(draft[$0.range]) }
            .joined(separator: "   ")
    }

    var body: some View {
        if !line.isEmpty {
            MentionedText(text: line, mentions: FileMentions.find(in: line), highlight: "", isCurrentMatch: false)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, ChatMetrics.composerInset)
                .accessibilityIdentifier("composerFileMentions")
        }
    }
}
