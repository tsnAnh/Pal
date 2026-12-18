#if os(iOS)
import CoreGraphics
import PalDesign
import XCTest

@MainActor
final class ChatWorkingRowHandoffE2ETests: E2ETestCase {
    func test1WorkingRowNeverDrawsOverTheReplyItHandsOffTo() throws {
        let app = launch(extraArguments: ["-\(AppearanceStore.defaultsKey)", AppearanceMode.light.rawValue])
        signInIfNeeded(app)
        openBot(app, "bot-beta")
        send(app, "SLOW handoff " + UUID().uuidString.prefix(4))
        let working = app.descendants(matching: .any)["assistantBubble-streaming"].firstMatch
        waitFor(working, timeout: 30, "working row")
        let composer = app.descendants(matching: .any)["composerField"].frame
        let probe = WorkingAvatarProbe(
            avatarColumn: working.frame.minX + ChatMetrics.workingAvatarSize / 2,
            pageColumn: working.frame.minX - 4,
            ceiling: 140,
            floor: composer.minY - 4
        )

        var drawn = 0
        var gone = 0
        var overlapping: [XCUIScreenshot] = []
        let deadline = Date().addingTimeInterval(60)
        while Date() < deadline, gone < 8 {
            let screenshot = XCUIScreen.main.screenshot()
            switch probe.read(screenshot) {
            case .absent: if drawn > 0 { gone += 1 }
            case .alone: drawn += 1; gone = 0
            case .overlapping: drawn += 1; gone = 0; overlapping.append(screenshot)
            }
        }

        for (index, screenshot) in overlapping.prefix(3).enumerated() {
            let attachment = XCTAttachment(screenshot: screenshot)
            attachment.name = "working-row-over-content-\(index)"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        shot(app, "working-row-after-reply")
        XCTAssertGreaterThan(drawn, 0, "the working row was drawn while the turn ran")
        XCTAssertGreaterThanOrEqual(gone, 8, "the working row left when the turn ended")
        XCTAssertTrue(overlapping.isEmpty, "the working row was drawn on top of other content in \(overlapping.count) of \(drawn) frames")
    }
}

private struct WorkingAvatarProbe {
    enum Reading { case absent, alone, overlapping }

    let avatarColumn: CGFloat
    let pageColumn: CGFloat
    let ceiling: CGFloat
    let floor: CGFloat

    private static let span: CGFloat = 6
    private static let clearance: CGFloat = 8
    private static let minimumHeight: CGFloat = 6
    private static let chromaFloor = 8
    private static let pageTolerance = 6

    func read(_ screenshot: XCUIScreenshot) -> Reading {
        guard let image = screenshot.image.cgImage else { return .absent }
        let scale = CGFloat(image.width) / screenshot.image.size.width
        let band = CGRect(
            x: pageColumn * scale, y: ceiling * scale,
            width: (avatarColumn + Self.span + 2 - pageColumn) * scale, height: (floor - ceiling) * scale
        ).integral
        guard let strip = image.cropping(to: band), let pixels = Pixels(strip) else { return .absent }
        let column = Int(((avatarColumn - pageColumn) * scale).rounded())
        let reach = Int(Self.span * scale)
        let columns = max(0, column - reach)...(column + reach)
        guard let run = longestChromaRun(in: pixels, columns: columns), CGFloat(run.count) / scale >= Self.minimumHeight else { return .absent }
        let clearance = Int(Self.clearance * scale)
        let neighbours = [run.lowerBound - clearance, run.upperBound - 1 + clearance].filter { (0..<pixels.height).contains($0) }
        let onPage = neighbours.allSatisfy { pixels.distance(x: column, y: $0, from: (0, $0)) <= Self.pageTolerance }
        return onPage ? .alone : .overlapping
    }

    private func longestChromaRun(in pixels: Pixels, columns: ClosedRange<Int>) -> Range<Int>? {
        var best: Range<Int>?
        var start: Int?
        for y in 0...pixels.height {
            let colored = y < pixels.height && columns.contains { pixels.chroma(x: $0, y: y) > Self.chromaFloor }
            if colored, start == nil { start = y }
            if !colored, let from = start {
                if y - from > best?.count ?? 0 { best = from..<y }
                start = nil
            }
        }
        return best
    }
}

private struct Pixels {
    let width: Int
    let height: Int
    private let bytes: [UInt8]

    init?(_ image: CGImage) {
        let columns = image.width
        let rows = image.height
        var data = [UInt8](repeating: 0, count: columns * rows * 4)
        let drawn = data.withUnsafeMutableBytes { buffer -> Bool in
            guard let context = CGContext(
                data: buffer.baseAddress, width: columns, height: rows, bitsPerComponent: 8, bytesPerRow: columns * 4,
                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            ) else { return false }
            context.draw(image, in: CGRect(x: 0, y: 0, width: columns, height: rows))
            return true
        }
        guard drawn else { return nil }
        width = columns
        height = rows
        bytes = data
    }

    private func channels(_ x: Int, _ y: Int) -> [Int] {
        let offset = (y * width + x) * 4
        return [Int(bytes[offset]), Int(bytes[offset + 1]), Int(bytes[offset + 2])]
    }

    func chroma(x: Int, y: Int) -> Int {
        let values = channels(x, y)
        return (values.max() ?? 0) - (values.min() ?? 0)
    }

    func distance(x: Int, y: Int, from other: (Int, Int)) -> Int {
        zip(channels(x, y), channels(other.0, other.1)).map { abs($0 - $1) }.max() ?? 0
    }
}
#endif
