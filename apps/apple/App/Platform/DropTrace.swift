import Foundation
import PalChat
import PalDiagnostics
#if os(macOS)
import AppKit
#endif

@MainActor
enum DropTrace {
    static let diagnostics = Diagnostics.osLog()

    private static let oncePerSession: Set<String> = ["validate", "update"]
    private static var seen: Set<String> = []

    static func reset() {
        seen = []
    }

    static func note(_ stage: String, items: [[String]], destination: String, verdict: String, refusal: String? = nil) {
        if oncePerSession.contains(stage), !seen.insert(stage).inserted { return }
        let sources = items.map { DropSource.classify(typeIdentifiers: $0).label }
        let reason = refusal.map { " reason=\($0)" } ?? ""
        let summary = "items=\(items.count) sources=\(sources) destination=\(destination)\(hostContext)"
        diagnostics.notice("attachments", "drop \(stage) verdict=\(verdict)\(reason) \(summary)")
    }

    private static var hostContext: String {
        #if os(macOS)
        let pasteboard = NSPasteboard(name: .drag).types?.map(\.rawValue) ?? []
        let responder = NSApp.keyWindow?.firstResponder.map { String(describing: type(of: $0)) } ?? "none"
        return " pasteboard=\(pasteboard) responder=\(responder)"
        #else
        return ""
        #endif
    }
}
