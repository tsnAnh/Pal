import CoreGraphics
import Foundation
import Testing

#if os(macOS)
import AppKit
import SwiftUI
#endif

@testable import Pal

@MainActor
@Suite("Report mask registry")
struct ReportMaskRegistryTests {
    #if os(macOS)
    private func window() -> NSWindow {
        NSWindow(contentRect: CGRect(x: 0, y: 0, width: 400, height: 300), styleMask: [.titled], backing: .buffered, defer: false)
    }

    @Test func aRegisteredRegionIsReportedWhileItsOwnerLives() {
        let registry = ReportMaskRegistry()
        let owner = NSObject()
        let id = UUID()
        registry.register(id, kind: .transcript, owner: owner) { _ in CGRect(x: 10, y: 20, width: 100, height: 50) }
        let found = registry.regions(in: window())
        #expect(found.rects == [CGRect(x: 10, y: 20, width: 100, height: 50)])
        #expect(found.hasTranscript)
        registry.unregister(id)
        #expect(registry.regions(in: window()).rects.isEmpty)
    }

    @Test func aRegionWhoseOwnerIsGoneIsDropped() {
        let registry = ReportMaskRegistry()
        var owner: NSObject? = NSObject()
        registry.register(UUID(), kind: .text, owner: owner!) { _ in CGRect(x: 0, y: 0, width: 5, height: 5) }
        #expect(registry.regions(in: window()).rects.count == 1)
        owner = nil
        #expect(registry.regions(in: window()).rects.isEmpty)
    }

    @Test func aTextRegionAloneIsNotATranscript() {
        let registry = ReportMaskRegistry()
        let owner = NSObject()
        registry.register(UUID(), kind: .text, owner: owner) { _ in CGRect(x: 0, y: 0, width: 5, height: 5) }
        let found = registry.regions(in: window())
        #expect(found.rects.count == 1)
        #expect(!found.hasTranscript)
    }

    @Test func emptyAndOffWindowFramesAreIgnored() {
        let registry = ReportMaskRegistry()
        let owner = NSObject()
        registry.register(UUID(), kind: .transcript, owner: owner) { _ in nil }
        registry.register(UUID(), kind: .text, owner: owner) { _ in .zero }
        let found = registry.regions(in: window())
        #expect(found.rects.isEmpty)
        #expect(!found.hasTranscript)
    }

    @Test func theReportMaskedModifierRegistersItsFrameInTheWindowAndLeavesWithIt() async throws {
        let registry = ReportMaskRegistry.shared
        let host = NSHostingView(rootView: Color.clear.frame(width: 200, height: 80).reportMasked(.transcript))
        let target = window()
        target.contentView = host
        host.frame = CGRect(x: 0, y: 0, width: 400, height: 300)
        host.layoutSubtreeIfNeeded()
        let appeared = await ReportHarness.eventually { registry.regions(in: target).hasTranscript }
        #expect(appeared)
        let rect = try #require(registry.regions(in: target).rects.first)
        #expect(abs(rect.width - 200) < 1)
        #expect(abs(rect.height - 80) < 1)
        target.contentView = NSView()
        let left = await ReportHarness.eventually { registry.regions(in: target).rects.isEmpty }
        #expect(left)
    }
    #endif
}
