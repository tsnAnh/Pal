import CryptoKit
import Foundation

public struct ImageReference: Sendable, Hashable, Identifiable {
    public enum Source: Sendable, Hashable {
        case hostPath(String)
        case remote(URL)
        case inline(Data)
    }

    public let source: Source
    public let name: String
    public let id: String

    public init(source: Source) {
        self.source = source
        switch source {
        case .hostPath(let path):
            id = Self.assetRef(forHostPath: path)
            name = Self.lastComponent(path)
        case .remote(let url):
            id = url.absoluteString
            name = Self.lastComponent(url.path)
        case .inline(let data):
            id = "inline:" + Self.digest(of: data)
            name = "image"
        }
    }

    public var assetRef: String? {
        if case .hostPath = source { id } else { nil }
    }

    public static func assetRef(forHostPath path: String) -> String {
        digest(of: Data("media\u{0}\(path)".utf8))
    }

    static func digest(of data: Data) -> String {
        SHA256.hash(data: data).prefix(16).map { String(format: "%02x", $0) }.joined()
    }

    private static func lastComponent(_ path: String) -> String {
        let name = path.replacingOccurrences(of: "\\", with: "/").split(separator: "/").last.map(String.init) ?? ""
        return name.isEmpty ? "image" : name
    }
}

public struct MessageContent: Sendable, Hashable {
    public var text: String
    public var images: [ImageReference]
    public var files: [FileReference] = []
}

public enum MessageImages {
    public enum Role: Sendable {
        case user
        case assistant
    }

    public static let imageExtensions: Set<String> = ["png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "heif", "tif", "tiff"]

    public static func extract(from text: String, role: Role, isStreaming: Bool = false) -> MessageContent {
        switch role {
        case .user: extractFromUser(text)
        case .assistant: extractFromAssistant(text, isStreaming: isStreaming)
        }
    }

    private static func extractFromUser(_ source: String) -> MessageContent {
        let (peeled, noted) = peelVisionNotes(source)
        let scrub = scrubInlineData(peeled)
        let text = scrub?.text ?? peeled
        var kept: [Substring] = []
        var images = noted
        for line in text.split(separator: "\n", omittingEmptySubsequences: false) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if let reference = userReference(in: trimmed) {
                images.append(reference)
            } else {
                kept.append(line)
            }
        }
        images += scrub?.unmatched(by: unique(images).count) ?? []
        guard !images.isEmpty else { return MessageContent(text: source, images: []) }
        let body = kept.filter { $0.trimmingCharacters(in: .whitespaces) != "[screenshot]" }
        return MessageContent(text: tidy(body.joined(separator: "\n")), images: unique(images))
    }

    private static func peelVisionNotes(_ text: String) -> (rest: String, images: [ImageReference]) {
        var rest = Substring(text)
        var images: [ImageReference] = []
        while let note = visionNote(at: rest) {
            if let reference = reference(forPath: note.path) { images.append(reference) }
            rest = note.rest
        }
        return (String(rest), images)
    }

    private static func visionNote(at text: Substring) -> (path: String, rest: Substring)? {
        guard text.hasPrefix("[The user sent an image") || text.hasPrefix("[The user attached an image"),
              let marker = text.range(of: "image_url: ")
        else { return nil }
        let lineEnd = text[marker.upperBound...].firstIndex(of: "\n") ?? text.endIndex
        guard let close = text[marker.upperBound..<lineEnd].firstIndex(of: "]") else { return nil }
        let tail = text[text.index(after: close)...]
        guard tail.isEmpty || tail.hasPrefix("\n\n") else { return nil }
        var path = text[marker.upperBound..<close].trimmingCharacters(in: .whitespaces)
        if path.hasSuffix(" ~") { path.removeLast(2) }
        return (path, tail.dropFirst(2))
    }

    private static func userReference(in line: String) -> ImageReference? {
        if line.hasPrefix("@image:") {
            return reference(forPath: unquote(String(line.dropFirst("@image:".count))))
        }
        if line.hasPrefix("[Image attached at: "), line.hasSuffix("]") {
            return reference(forPath: String(line.dropFirst("[Image attached at: ".count).dropLast()))
        }
        return inlineReference(in: line) ?? remoteImageReference(in: line)
    }

    private static let assistantMarkers = ["MEDIA:", "::preview{", "data:image/"].map { Array($0.utf8) }

    private static func mayCarryMedia(_ text: String) -> Bool {
        let scanned = text.utf8.withContiguousStorageIfAvailable { haystack in
            assistantMarkers.contains { needle in
                memmem(haystack.baseAddress, haystack.count, needle, needle.count) != nil
            }
        }
        return scanned ?? true
    }

    private static func extractFromAssistant(_ text: String, isStreaming: Bool) -> MessageContent {
        guard mayCarryMedia(text) else { return MessageContent(text: text, images: []) }
        let split = MessageFiles.extract(from: text, isStreaming: isStreaming)
        var body = split.text
        var images: [ImageReference] = []
        var videos: [URL] = []
        var search = body.startIndex..<body.endIndex
        while let tag = body.range(of: "MEDIA:", range: search) {
            var cursor = tag.upperBound
            while cursor < body.endIndex, body[cursor] == " " || body[cursor] == "\t" { cursor = body.index(after: cursor) }
            let tokenStart = cursor
            while cursor < body.endIndex, !body[cursor].isWhitespace { cursor = body.index(after: cursor) }
            let token = String(body[tokenStart..<cursor]).trimmingCharacters(in: CharacterSet(charactersIn: ".,;:!?)]}>"))
            let video = remoteVideoURL(in: unquote(token))
            if let reference = reference(forPath: unquote(token)) ?? remoteImageReference(in: token) {
                images.append(reference)
                body.removeSubrange(tag.lowerBound..<cursor)
                search = dropBlankLine(in: &body, at: tag.lowerBound)..<body.endIndex
            } else if let video {
                videos.append(video)
                body.removeSubrange(tag.lowerBound..<cursor)
                search = dropBlankLine(in: &body, at: tag.lowerBound)..<body.endIndex
            } else {
                search = cursor..<body.endIndex
            }
        }
        let scrub = scrubInlineData(body)
        body = scrub?.text ?? body
        var kept: [Substring] = []
        for line in body.split(separator: "\n", omittingEmptySubsequences: false) {
            if let inline = inlineReference(in: line.trimmingCharacters(in: .whitespaces)) {
                images.append(inline)
            } else {
                kept.append(line)
            }
        }
        images += scrub?.unmatched(by: unique(images).count) ?? []
        guard !images.isEmpty || !videos.isEmpty else { return MessageContent(text: split.text, images: [], files: split.files) }
        let videoLines = videos.map(\.absoluteString).joined(separator: "\n\n")
        let remaining = tidy(kept.joined(separator: "\n"))
        let joined = [remaining, videoLines].filter { !$0.isEmpty }.joined(separator: "\n\n")
        return MessageContent(text: joined, images: unique(images), files: split.files)
    }

    private static func dropBlankLine(in body: inout String, at position: String.Index) -> String.Index {
        let lineStart = body[..<position].lastIndex(of: "\n").map { body.index(after: $0) } ?? body.startIndex
        let lineEnd = body[position...].firstIndex(of: "\n") ?? body.endIndex
        guard body[lineStart..<lineEnd].allSatisfy(\.isWhitespace) else { return position }
        let upper = lineEnd < body.endIndex ? body.index(after: lineEnd) : lineEnd
        body.removeSubrange(lineStart..<upper)
        return lineStart
    }

    static func remoteVideoURL(in token: String) -> URL? {
        let lowered = token.lowercased()
        guard lowered.hasPrefix("https://") || lowered.hasPrefix("http://"),
              !token.contains(where: \.isWhitespace),
              let url = URL(string: token), url.host() != nil,
              MediaLink.isInlinePlayableVideo(url)
        else { return nil }
        return url
    }

    private static func reference(forPath raw: String) -> ImageReference? {
        let path = raw.trimmingCharacters(in: .whitespaces)
        guard !path.isEmpty, !path.contains("\u{0}") else { return nil }
        if path.lowercased().hasPrefix("http://") || path.lowercased().hasPrefix("https://") {
            return remoteImageReference(in: path)
        }
        guard !path.contains("://"), !path.lowercased().hasPrefix("data:") else { return nil }
        let ext = (path as NSString).pathExtension.lowercased()
        guard imageExtensions.contains(ext) else { return nil }
        return ImageReference(source: .hostPath(path))
    }

    private static func remoteImageReference(in text: String) -> ImageReference? {
        guard text.lowercased().hasPrefix("https://") || text.lowercased().hasPrefix("http://"),
              !text.contains(where: \.isWhitespace),
              let url = URL(string: text), url.host() != nil,
              imageExtensions.contains(url.pathExtension.lowercased())
        else { return nil }
        return ImageReference(source: .remote(url))
    }

    private static func inlineReference(in line: String) -> ImageReference? {
        guard line.hasPrefix("data:image/"), let marker = line.range(of: ";base64,") else { return nil }
        let payload = String(line[marker.upperBound...])
        guard let data = Data(base64Encoded: payload), !data.isEmpty else { return nil }
        return ImageReference(source: .inline(data))
    }

    private struct ScrubbedData {
        var text: String
        var blobs: [ImageReference]

        func unmatched(by named: Int) -> [ImageReference] {
            Array(blobs.dropFirst(named))
        }
    }

    private static let inlineMarker = Array("data:image/".utf8)
    private static let base64Marker = Array(";base64,".utf8)
    private static let minHiddenPayload = 256
    private static let newline = UInt8(ascii: "\n")

    private static func scrubInlineData(_ source: String) -> ScrubbedData? {
        var contiguous = source
        let offset = { source.utf8.index(source.utf8.startIndex, offsetBy: $0) }
        return contiguous.withUTF8 { bytes -> ScrubbedData? in
            var kept = ""
            var copied = 0
            var blobs: [ImageReference] = []
            var cursor = 0
            while let hit = find(inlineMarker, in: bytes, from: cursor) {
                guard let payload = hiddenPayload(in: bytes, markerAt: hit) else {
                    cursor = hit + inlineMarker.count
                    continue
                }
                var lineStart = hit
                while lineStart > 0, bytes[lineStart - 1] != newline { lineStart -= 1 }
                var lineEnd = payload.upperBound
                while lineEnd < bytes.count, bytes[lineEnd] != newline { lineEnd += 1 }
                let startsLine = bytes[lineStart..<hit].allSatisfy(isBlank)
                let endsLine = bytes[payload.upperBound..<lineEnd].allSatisfy(isBlank)
                let chars = UnsafeBufferPointer(rebasing: bytes[payload])
                let data = startsLine && endsLine ? Data(base64Encoded: Data(chars)) : nil
                blobs.append(ImageReference(source: .inline(data.flatMap { $0.isEmpty ? nil : $0 } ?? fingerprint(of: chars))))
                var cut = startsLine ? lineStart : hit
                while !startsLine, cut > lineStart, isBlank(bytes[cut - 1]) { cut -= 1 }
                kept += source[offset(copied)..<offset(cut)]
                copied = startsLine && lineEnd < bytes.count ? lineEnd + 1 : lineEnd
                cursor = copied
            }
            guard !blobs.isEmpty else { return nil }
            kept += source[offset(copied)...]
            return ScrubbedData(text: kept, blobs: blobs)
        }
    }

    private static func hiddenPayload(in bytes: UnsafeBufferPointer<UInt8>, markerAt hit: Int) -> Range<Int>? {
        let subtypeStart = hit + inlineMarker.count
        var cursor = subtypeStart
        while cursor < bytes.count, cursor - subtypeStart < 32, isSubtypeByte(bytes[cursor]) { cursor += 1 }
        guard cursor > subtypeStart, matches(base64Marker, in: bytes, at: cursor) else { return nil }
        let start = cursor + base64Marker.count
        var end = start
        while end < bytes.count, isBase64Byte(bytes[end]) { end += 1 }
        return end - start >= minHiddenPayload ? start..<end : nil
    }

    private static func fingerprint(of payload: UnsafeBufferPointer<UInt8>) -> Data {
        var data = Data(payload.prefix(64))
        data.append(contentsOf: payload.suffix(64))
        data.append(contentsOf: String(payload.count).utf8)
        return data
    }

    private static func find(_ needle: [UInt8], in bytes: UnsafeBufferPointer<UInt8>, from start: Int) -> Int? {
        guard start < bytes.count, let base = bytes.baseAddress,
              let found = memmem(base + start, bytes.count - start, needle, needle.count)
        else { return nil }
        return base.distance(to: found.assumingMemoryBound(to: UInt8.self))
    }

    private static func matches(_ needle: [UInt8], in bytes: UnsafeBufferPointer<UInt8>, at index: Int) -> Bool {
        index + needle.count <= bytes.count && needle.indices.allSatisfy { bytes[index + $0] == needle[$0] }
    }

    private static func isSubtypeByte(_ byte: UInt8) -> Bool {
        (byte >= 0x61 && byte <= 0x7A) || (byte >= 0x30 && byte <= 0x39) || byte == 0x2B || byte == 0x2D || byte == 0x2E
    }

    private static func isBase64Byte(_ byte: UInt8) -> Bool {
        (byte >= 0x41 && byte <= 0x5A) || (byte >= 0x61 && byte <= 0x7A) || (byte >= 0x30 && byte <= 0x39)
            || byte == 0x2B || byte == 0x2F || byte == 0x3D
    }

    private static func isBlank(_ byte: UInt8) -> Bool {
        byte == 0x20 || byte == 0x09 || byte == 0x0D
    }

    private static func unquote(_ value: String) -> String {
        guard let first = value.first, "`\"'".contains(first) else { return value }
        let rest = value.dropFirst()
        guard let end = rest.firstIndex(of: first) else { return value }
        return String(rest[rest.startIndex..<end])
    }

    private static func unique(_ images: [ImageReference]) -> [ImageReference] {
        var seen: Set<String> = []
        return images.filter { seen.insert($0.id).inserted }
    }

    private static func tidy(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
