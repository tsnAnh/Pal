import CoreGraphics
import Foundation
#if os(iOS)
import UIKit

typealias ReportWindow = UIWindow
#elseif os(macOS)
import AppKit

typealias ReportWindow = NSWindow
#endif

@MainActor
final class ReportMaskRegistry {
    enum Kind: Sendable {
        case transcript
        case text
    }

    struct Regions: Equatable {
        var rects: [CGRect]
        var hasTranscript: Bool
    }

    typealias Frame = @MainActor (ReportWindow) -> CGRect?

    private struct Entry {
        weak var owner: AnyObject?
        let kind: Kind
        let frame: Frame
    }

    static let shared = ReportMaskRegistry()

    private var entries: [UUID: Entry] = [:]

    func register(_ id: UUID, kind: Kind, owner: AnyObject, frame: @escaping Frame) {
        entries[id] = Entry(owner: owner, kind: kind, frame: frame)
    }

    func unregister(_ id: UUID) {
        entries[id] = nil
    }

    func regions(in window: ReportWindow) -> Regions {
        entries = entries.filter { $0.value.owner != nil }
        var found = Regions(rects: [], hasTranscript: false)
        for entry in entries.values {
            guard let rect = entry.frame(window), Self.isUsable(rect) else { continue }
            found.rects.append(rect)
            if entry.kind == .transcript { found.hasTranscript = true }
        }
        return found
    }

    private static func isUsable(_ rect: CGRect) -> Bool {
        !rect.isNull && !rect.isInfinite && !rect.isEmpty
    }
}
