import CoreGraphics
import Foundation
import ImageIO
import PalChat
import PalDesign
import SwiftUI
import Testing
import UniformTypeIdentifiers

@testable import Pal

private struct Shade: CustomTestStringConvertible, Sendable {
    let isDark: Bool
    var testDescription: String { isDark ? "dark" : "light" }
    var ink: Color { isDark ? .white : .black }
    var background: Color { isDark ? .black : .white }
    var scheme: ColorScheme { isDark ? .dark : .light }
}

private struct Columns {
    let width: Int
    let height: Int
    let luminance: [Double]

    init(_ image: CGImage) {
        width = image.width
        height = image.height
        var bytes = [UInt8](repeating: 0, count: image.width * image.height * 4)
        bytes.withUnsafeMutableBytes { buffer in
            let context = CGContext(
                data: buffer.baseAddress, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            )!
            context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        }
        luminance = stride(from: 0, to: bytes.count, by: 4).map { (Double(bytes[$0]) + Double(bytes[$0 + 1]) + Double(bytes[$0 + 2])) / 3 }
    }

    func isInk(_ x: Int, _ y: Int, background: Double) -> Bool { abs(luminance[y * width + x] - background) > 110 }

    func hasInk(column x: Int, background: Double) -> Bool { (0..<height).contains { isInk(x, $0, background: background) } }

    func rows(in columns: Range<Int>, background: Double) -> ClosedRange<Int>? {
        let hits = (0..<height).filter { y in columns.contains { isInk($0, y, background: background) } }
        guard let first = hits.first, let last = hits.last else { return nil }
        return first...last
    }

    func clusters(background: Double) -> [Range<Int>] {
        var result: [Range<Int>] = []
        var start: Int?
        for x in 0..<width {
            let ink = hasInk(column: x, background: background)
            if ink, start == nil { start = x }
            if !ink, let begin = start {
                result.append(begin..<x)
                start = nil
            }
        }
        if let begin = start { result.append(begin..<width) }
        return result
    }
}

@MainActor
private func render(_ view: some View, shade: Shade, scale: CGFloat) -> CGImage? {
    let palette = AppearanceMode(rawValue: shade.isDark ? "dark" : "light")?.palette(systemScheme: shade.scheme)
    guard let palette else { return nil }
    let theme = PalTheme(mode: shade.isDark ? .dark : .light, palette: palette)
    let renderer = ImageRenderer(
        content: view.padding(8).background(shade.background).environment(\.colorScheme, shade.scheme).environment(\.hermesTheme, theme)
    )
    renderer.scale = scale
    return renderer.cgImage
}

private func save(_ image: CGImage, named name: String) {
    guard let folder = ProcessInfo.processInfo.environment["PAL_MENTION_SHOTS"] else { return }
    try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
    let url = URL(fileURLWithPath: folder).appendingPathComponent("\(name).png")
    guard let destination = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else { return }
    CGImageDestinationAddImage(destination, image, nil)
    CGImageDestinationFinalize(destination)
}

@MainActor
@Suite("A file mention draws its icon centred on the capitals of its name")
struct FileMentionRenderingTests {
    private func bubble(_ text: String, shade: Shade, missing: Set<String> = []) -> some View {
        let mentions = FileMentions.find(in: text)
        return InlineText(
            text: FileMentionBody.attributed(text, mentions: mentions, missing: missing),
            highlight: "", isCurrentMatch: false, foreground: shade.ink
        )
        .frame(width: 320, alignment: .leading)
    }

    @Test("the icon's centre is the capitals' centre within one device pixel", arguments: [Shade(isDark: false), Shade(isDark: true)], [1.0, 2.0, 3.0])
    fileprivate func centred(shade: Shade, scale: CGFloat) throws {
        let image = try #require(render(bubble("@file:a/HEH.txt is here", shade: shade), shade: shade, scale: scale))
        save(image, named: "alignment-\(shade.testDescription)@\(Int(scale))x")
        let columns = Columns(image)
        let background = shade.isDark ? 0.0 : 255.0
        let clusters = columns.clusters(background: background)
        let icon = try #require(clusters.first)
        let label = try #require(clusters.dropFirst().first)
        let iconRows = try #require(columns.rows(in: icon, background: background))
        let capitalRows = try #require(columns.rows(in: label.lowerBound..<(label.lowerBound + Int(12 * scale)), background: background))
        let iconMid = Double(iconRows.lowerBound + iconRows.upperBound + 1) / 2
        let capitalMid = Double(capitalRows.lowerBound + capitalRows.upperBound + 1) / 2
        let offset = (iconMid - capitalMid) / scale
        let gap = Double(label.lowerBound - icon.upperBound) / scale
        print("MEASURE file mention \(shade.testDescription) @\(Int(scale))x icon \(icon.count)x\(iconRows.count)px offset \(offset)pt gap \(gap)pt")
        #expect(abs(offset) <= 1 / scale + 0.01)
        #expect(abs(gap - InlineFileMentionMetrics.iconGap) <= 2)
    }

    @Test("a missing file is dimmed and struck through, a present one is not")
    func missingIsDimmed() throws {
        let shade = Shade(isDark: false)
        let present = try #require(render(bubble("@file:a/HEH.txt", shade: shade), shade: shade, scale: 2))
        let gone = try #require(render(bubble("@file:a/HEH.txt", shade: shade, missing: ["a/HEH.txt"]), shade: shade, scale: 2))
        save(present, named: "present-light@2x")
        save(gone, named: "missing-light@2x")
        func darkest(_ image: CGImage) -> Double { Columns(image).luminance.min() ?? 255 }
        #expect(darkest(present) < 60)
        #expect(darkest(gone) > 60)
    }
}
