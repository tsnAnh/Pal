import CoreGraphics
import CoreText
import Foundation
import ImageIO
import Testing
import UniformTypeIdentifiers
import Vision

@testable import PalReport

struct ScreenshotMaskTests {
    private struct Pixels {
        let width: Int
        let height: Int
        let bytes: [UInt8]

        func rgb(_ x: Int, _ y: Int) -> [UInt8] {
            let offset = (y * width + x) * 4
            return Array(bytes[offset..<offset + 3])
        }
    }

    private static func context(width: Int, height: Int) -> CGContext {
        CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        )!
    }

    private static func png(_ image: CGImage) -> Data {
        let data = NSMutableData()
        let destination = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil)!
        CGImageDestinationAddImage(destination, image, nil)
        CGImageDestinationFinalize(destination)
        return data as Data
    }

    private static func whiteImage(width: Int, height: Int) -> Data {
        let context = context(width: width, height: height)
        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        return png(context.makeImage()!)
    }

    private static func noiseImage(width: Int, height: Int) -> Data {
        let context = context(width: width, height: height)
        let buffer = context.data!.assumingMemoryBound(to: UInt8.self)
        var state: UInt64 = 0x9E37_79B9_7F4A_7C15
        for index in 0..<(width * height * 4) {
            state = state &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
            buffer[index] = index % 4 == 3 ? 255 : UInt8(truncatingIfNeeded: state >> 33)
        }
        return png(context.makeImage()!)
    }

    private static func textImage(_ text: String) -> Data {
        let context = context(width: 1_400, height: 240)
        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: 1_400, height: 240))
        let font = CTFontCreateWithName("Helvetica-Bold" as CFString, 64, nil)
        let attributes: [CFString: Any] = [
            kCTFontAttributeName: font, kCTForegroundColorFromContextAttributeName: true,
        ]
        let line = CTLineCreateWithAttributedString(CFAttributedStringCreate(nil, text as CFString, attributes as CFDictionary)!)
        context.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
        context.textPosition = CGPoint(x: 40, y: 90)
        CTLineDraw(line, context)
        return png(context.makeImage()!)
    }

    private static func decode(_ data: Data) -> Pixels? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil), let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return nil }
        let context = context(width: image.width, height: image.height)
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let bytes = Array(UnsafeBufferPointer(start: context.data!.assumingMemoryBound(to: UInt8.self), count: image.width * image.height * 4))
        return Pixels(width: image.width, height: image.height, bytes: bytes)
    }

    private static func recognized(_ data: Data) throws -> String {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        try VNImageRequestHandler(data: data).perform([request])
        let strings = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
        return strings.joined(separator: " ").uppercased().filter { $0.isLetter || $0.isNumber }
    }

    @Test func theTokenIsReadableBeforeMaskingAndGoneAfterwards() throws {
        let image = Self.textImage("sk-test-0000000000000000FAKE")
        let before = try Self.recognized(image)
        #expect(before.contains("FAKE"))
        let masked = try #require(ScreenshotMask.apply(to: image, scale: 1, covering: [CGRect(x: 0, y: 60, width: 1_400, height: 120)]))
        let after = try Self.recognized(masked)
        #expect(!after.contains("FAKE"))
        #expect(!after.contains("SKTEST"))
    }

    @Test func onlyThePixelsInsideTheRectChangeAndRectsAreInTopLeftPoints() throws {
        let image = Self.whiteImage(width: 800, height: 400)
        let masked = try #require(ScreenshotMask.apply(to: image, scale: 2, covering: [CGRect(x: 100, y: 50, width: 200, height: 100)]))
        let pixels = try #require(Self.decode(masked))
        #expect(pixels.width == 800)
        #expect(pixels.height == 400)
        #expect(pixels.rgb(300, 200) != [255, 255, 255])
        #expect(pixels.rgb(205, 105) != [255, 255, 255])
        #expect(pixels.rgb(590, 290) != [255, 255, 255])
        #expect(pixels.rgb(150, 200) == [255, 255, 255])
        #expect(pixels.rgb(300, 50) == [255, 255, 255])
        #expect(pixels.rgb(300, 330) == [255, 255, 255])
        #expect(pixels.rgb(650, 200) == [255, 255, 255])
        #expect(pixels.rgb(0, 0) == [255, 255, 255])
        #expect(pixels.rgb(799, 399) == [255, 255, 255])
    }

    @Test func aCoveredRegionIsAUniformOpaqueFillWithADashedRedOutline() throws {
        let image = Self.whiteImage(width: 800, height: 600)
        let masked = try #require(ScreenshotMask.apply(to: image, scale: 1, covering: [CGRect(x: 100, y: 100, width: 400, height: 300)]))
        let pixels = try #require(Self.decode(masked))
        let fill = pixels.rgb(300, 250)
        #expect(fill != [255, 255, 255])
        for (x, y) in [(200, 200), (400, 300), (250, 350), (450, 150), (300, 200)] {
            #expect(pixels.rgb(x, y) == fill)
        }
        func isRed(_ rgb: [UInt8]) -> Bool { rgb[0] > 180 && rgb[1] < 90 && rgb[2] < 90 }
        let topEdgeRows = (100..<130).map { y in (100..<500).filter { isRed(pixels.rgb($0, y)) }.count }
        let redOnTop = topEdgeRows.max() ?? 0
        #expect(redOnTop > 40)
        #expect(redOnTop < 300)
        #expect(!isRed(pixels.rgb(90, 100)))
        #expect(pixels.rgb(90, 250) == [255, 255, 255])
    }

    @Test func coveringTheWholeImageKeepsTheSameFillAndOutline() throws {
        let image = Self.whiteImage(width: 400, height: 300)
        let masked = try #require(ScreenshotMask.cover(entireImage: image))
        let pixels = try #require(Self.decode(masked))
        let fill = pixels.rgb(200, 150)
        #expect(fill != [255, 255, 255])
        #expect(pixels.rgb(0, 0) == fill)
        #expect(pixels.rgb(399, 299) == fill)
        let redRows = (0..<30).filter { y in (0..<400).contains { x in let p = pixels.rgb(x, y); return p[0] > 180 && p[1] < 90 && p[2] < 90 } }
        #expect(!redRows.isEmpty)
    }

    @Test func aRectHangingOffTheImageIsClippedWithoutFailing() throws {
        let image = Self.whiteImage(width: 200, height: 100)
        let masked = try #require(ScreenshotMask.apply(to: image, scale: 1, covering: [CGRect(x: -50, y: -50, width: 120, height: 120)]))
        let pixels = try #require(Self.decode(masked))
        #expect(pixels.rgb(10, 10) != [255, 255, 255])
        #expect(pixels.rgb(150, 80) == [255, 255, 255])
    }

    @Test func coverEntireImagePaintsEveryPixel() throws {
        let image = Self.whiteImage(width: 300, height: 200)
        let masked = try #require(ScreenshotMask.cover(entireImage: image))
        let pixels = try #require(Self.decode(masked))
        for (x, y) in [(0, 0), (299, 0), (0, 199), (299, 199), (150, 100)] {
            #expect(pixels.rgb(x, y) != [255, 255, 255])
        }
    }

    @Test func undecodableInputAndBadScaleGiveNothing() {
        #expect(ScreenshotMask.apply(to: Data("not an image".utf8), scale: 1, covering: []) == nil)
        #expect(ScreenshotMask.apply(to: Data(), scale: 1, covering: []) == nil)
        #expect(ScreenshotMask.cover(entireImage: Data("not an image".utf8)) == nil)
        #expect(ScreenshotMask.apply(to: Self.whiteImage(width: 10, height: 10), scale: 0, covering: []) == nil)
    }

    @Test func aLargeImageIsDownscaledToTheLongEdgeLimit() throws {
        let image = Self.whiteImage(width: 4_000, height: 3_000)
        let masked = try #require(ScreenshotMask.apply(to: image, scale: 3, covering: [CGRect(x: 0, y: 0, width: 100, height: 100)]))
        let pixels = try #require(Self.decode(masked))
        #expect(max(pixels.width, pixels.height) <= ReportLimits.screenshotLongEdge)
        #expect(pixels.width == 1_600)
        #expect(pixels.height == 1_200)
        #expect(pixels.rgb(10, 10) != [255, 255, 255])
        #expect(pixels.rgb(1_500, 1_100) == [255, 255, 255])
    }

    @Test func aHeavyImageFallsBackToASmallerFileThatFitsTheCap() throws {
        let image = Self.noiseImage(width: 3_000, height: 2_000)
        let masked = try #require(ScreenshotMask.apply(to: image, scale: 2, covering: [CGRect(x: 0, y: 0, width: 50, height: 50)]))
        #expect(masked.count <= ReportLimits.screenshotBytes)
        #expect(masked.starts(with: [0xFF, 0xD8, 0xFF]))
        let pixels = try #require(Self.decode(masked))
        #expect(max(pixels.width, pixels.height) <= ReportLimits.screenshotLongEdge)
    }

    @Test func aSmallImageStaysPngAtItsOwnSize() throws {
        let masked = try #require(ScreenshotMask.apply(to: Self.whiteImage(width: 320, height: 200), scale: 2, covering: []))
        #expect(masked.starts(with: [0x89, 0x50, 0x4E, 0x47]))
        let pixels = try #require(Self.decode(masked))
        #expect(pixels.width == 320)
        #expect(pixels.height == 200)
    }
}
