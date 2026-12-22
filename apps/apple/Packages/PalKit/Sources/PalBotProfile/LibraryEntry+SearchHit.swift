import Foundation
import PalRoster

extension LibraryEntry {
    public init(_ hit: FileHit) {
        let kind: LibraryEntryKind = switch hit.kind {
        case .link: .link
        case .media: .media
        case .file, .other: .file
        }
        self.init(
            id: hit.itemID,
            kind: kind,
            title: hit.title,
            kindLabel: hit.subtitle,
            url: hit.webURL,
            assetRef: hit.assetRef,
            mime: hit.mime,
            occurredAt: hit.occurredAt ?? .distantPast
        )
    }
}
