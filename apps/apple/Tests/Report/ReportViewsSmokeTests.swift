#if os(macOS)
import AppKit
import Foundation
import PalBlackBox
import PalDesign
import PalReport
import SwiftUI
import Testing

@testable import Pal

@MainActor
private struct ReportScene {
    let name: String
    let width: CGFloat
    let height: CGFloat
    let view: AnyView
}

@MainActor
private enum ReportSceneRender {
    static func bitmap(_ scene: ReportScene, dark: Bool) -> NSBitmapImageRep? {
        let root = scene.view
            .frame(width: scene.width, height: scene.height)
            .background(PalTokens.content)
            .hermesTheme(mode: dark ? .dark : .light)
            .environment(\.colorScheme, dark ? .dark : .light)
        let host = NSHostingView(rootView: root)
        host.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        let frame = CGRect(x: 0, y: 0, width: scene.width, height: scene.height)
        let window = NSWindow(contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
        window.appearance = host.appearance
        window.contentView = host
        window.setFrameOrigin(CGPoint(x: -20_000, y: -20_000))
        window.orderFrontRegardless()
        defer { window.orderOut(nil) }
        host.frame = frame
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.15))
        host.layoutSubtreeIfNeeded()
        guard let bitmap = host.bitmapImageRepForCachingDisplay(in: frame) else { return nil }
        host.cacheDisplay(in: frame, to: bitmap)
        return bitmap
    }
}

@MainActor
@Suite("Report views")
struct ReportViewsSmokeTests {
    private static let sentence = "The question card vanishes after I answer it."
    private static let longSentence = "After I answer a question the card disappears completely and pulling the list up and down shows nothing. "
        + "Leaving and coming back sometimes brings it back and sometimes not. It happened twice yesterday in the chat with Chief, "
        + "this morning again in the chat with the Pal bot, and this time even the text above the card was lost."

    private func storedReport(workaround: String? = nil, state: ReportState = .fixing) -> StoredReport {
        var report = StoredReport(
            key: "fixture", createdAt: Date(timeIntervalSince1970: 1_800_000_000), accountID: "a", sentence: Self.sentence,
            device: "iPhone 17", appVersion: "1.0", build: "261222.0833", problem: nil, includesChat: false, hasScreenshot: true
        )
        report.delivery = .sent(number: 12)
        report.status = ReportStatus(state: state, joined: 1, workaround: workaround, receivedAt: Date(timeIntervalSince1970: 1_800_000_120))
        report.firstSeen = [
            ReportState.reproduced.rawValue: Date(timeIntervalSince1970: 1_800_000_540),
            ReportState.fixing.rawValue: Date(timeIntervalSince1970: 1_800_000_600),
        ]
        return report
    }

    private func previewSnapshot() -> ReportPreview {
        var snapshot = ReportPlantedBox.snapshot()
        snapshot.marks = [BlackBoxMark(kind: .rowVanished, at: max(0, snapshot.durationMs - 1_500))]
        return ReportPreview.make(from: snapshot, bytes: 41_000)
    }

    private func scenes(_ harness: ReportHarness, emit: (ReportScene) throws -> Void) async throws {
        harness.capture = ReportTestImage.capture(maskRects: [ReportTestImage.upperRegion], hasTranscript: true, onChatRoute: true)
        let center = await harness.ownerCenter()
        func form(_ text: String = Self.sentence) async -> ReportFormModel {
            center.sheet = nil
            center.beginReport()
            let model = center.activeForm!
            await model.loadPreview()
            await model.settleScreenshot()
            model.sentence = text
            return model
        }
        func formView(_ model: ReportFormModel) -> AnyView { AnyView(ReportFormView(model: model, center: center)) }

        func add(_ name: String, tall: Bool = true, _ view: AnyView) { Self.emit(emit, name, tall: tall, view) }

        let editing = await form()
        add("form", formView(editing))
        let empty = await form("")
        add("form-empty", formView(empty))
        add("form-long", formView(await form(Self.longSentence)))
        let sending = await form()
        let flight = Task { await sending.send() }
        await Task.yield()
        add("sending", formView(sending))
        await flight.value

        harness.live = false
        let offline = await form()
        await offline.send()
        add("offline", formView(offline))
        harness.live = true
        harness.gateway.set(send: .refuse("invalid_params"))
        let failed = await form()
        await failed.send()
        add("error", formView(failed))
        harness.gateway.set(send: .accept(12))

        try await staticScenes(harness, center: center, editing: editing, emit: emit)
    }

    private static func emit(_ emit: (ReportScene) throws -> Void, _ name: String, tall: Bool, _ view: AnyView) {
        try? emit(ReportScene(name: "\(name)-phone", width: 390, height: tall ? 780 : 260, view: view))
        try? emit(ReportScene(name: "\(name)-mac", width: 560, height: tall ? 620 : 200, view: view))
    }

    private func staticScenes(
        _ harness: ReportHarness, center: ReportCenter, editing: ReportFormModel, emit: (ReportScene) throws -> Void
    ) async throws {
        func add(_ name: String, tall: Bool = true, _ view: AnyView) { Self.emit(emit, name, tall: tall, view) }
        let preview = previewSnapshot()
        add("preview", AnyView(ReportPreviewContent(preview: preview, deviceLine: "iPhone 17, iOS 26.2, Pal 1.0 (261222.0833)", back: {})))
        add("preview-loading", AnyView(ReportPreviewContent(preview: nil, deviceLine: "iPhone 17, iOS 26.2, Pal 1.0 (261222.0833)", back: {})))

        let report = storedReport(workaround: "quit the chat and reopen it, the answer is still there.")
        let progress = ReportProgress.derive(from: report, runningBuild: "261222.0833", updateStaged: false)
        add("track", AnyView(ReportTrackContent(report: report, progress: progress, close: {}, retry: {})))
        var unsent = storedReport()
        unsent.delivery = .failed(reason: "invalid_params")
        unsent.status = nil
        add(
            "track-unsent",
            AnyView(ReportTrackContent(
                report: unsent, progress: ReportProgress.derive(from: unsent, runningBuild: "1", updateStaged: false), close: {}, retry: {}
            ))
        )

        add("pill", tall: false, AnyView(ReportPillView(thumbnail: editing.screenshot, report: {}).frame(maxHeight: .infinity, alignment: .bottom).padding(8)))
        add("crash", tall: false, AnyView(ReportCrashPillView(skip: {}, send: {}).frame(maxHeight: .infinity, alignment: .bottom).padding(8)))
        add(
            "fixed", tall: false,
            AnyView(ReportFixedCardView(sentence: Self.sentence, actionTitle: "Update", act: {}).frame(maxHeight: .infinity, alignment: .top).padding(8))
        )

        let owner = harness.account
        harness.account = "https://pal.example.test|someone-else"
        let fresh = await harness.ownerCenter()
        harness.account = owner
        add("empty", tall: false, AnyView(ReportListView(center: fresh)))
        add("list", AnyView(ReportListView(center: center).padding(.top, 8)))
    }

    @Test func everyReportStateBuildsInBothColorSchemes() async throws {
        try await ReportHarness.run { harness in
            var rendered = 0
            try await scenes(harness) { scene in
                for dark in [false, true] {
                    let bitmap = try #require(ReportSceneRender.bitmap(scene, dark: dark), "\(scene.name) \(dark ? "dark" : "light")")
                    #expect(bitmap.pixelsWide > 0 && bitmap.pixelsHigh > 0)
                    rendered += 1
                }
            }
            #expect(rendered >= 60)
        }
    }
}
#endif
