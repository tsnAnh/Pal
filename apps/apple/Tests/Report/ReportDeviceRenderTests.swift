#if os(iOS)
import Foundation
import PalDesign
import SwiftUI
import Testing
import UIKit

@testable import Pal

@MainActor
@Suite("Report banners on a device")
struct ReportDeviceRenderTests {
    private struct Scene {
        let name: String
        let alignment: Alignment
        let view: AnyView
    }

    private static let sentence = "The reply vanished after I sent it"

    private static var scenes: [Scene] {
        [
            Scene(name: "pill", alignment: .bottom, view: AnyView(ReportPillView(thumbnail: nil, report: {}).padding(.bottom, 80))),
            Scene(name: "crash", alignment: .bottom, view: AnyView(ReportCrashPillView(skip: {}, send: {}).padding(.horizontal, 16).padding(.bottom, 80))),
            Scene(
                name: "fixed", alignment: .top,
                view: AnyView(ReportFixedCardView(sentence: sentence, actionTitle: "Update", act: {}).padding(.horizontal, 16).padding(.top, 70))
            ),
        ]
    }

    private func render(_ scene: Scene, dark: Bool) -> UIImage {
        let size = UIScreen.main.bounds.size
        let root = ZStack(alignment: scene.alignment) {
            PalTokens.content
            scene.view
        }
        .frame(width: size.width, height: size.height)
        .hermesTheme(mode: dark ? .dark : .light)
        let host = UIHostingController(rootView: root)
        host.overrideUserInterfaceStyle = dark ? .dark : .light
        let windowScene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
        let window = windowScene.map { UIWindow(windowScene: $0) } ?? UIWindow(frame: CGRect(origin: .zero, size: size))
        window.frame = CGRect(origin: .zero, size: size)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = host.overrideUserInterfaceStyle
        window.rootViewController = host
        window.isHidden = false
        host.view.frame = window.bounds
        host.view.layoutIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        defer { window.isHidden = true }
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        return UIGraphicsImageRenderer(size: size, format: format).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
    }

    private func distinctColors(_ image: UIImage) -> Int {
        guard let cg = image.cgImage else { return 0 }
        let width = 64, height = 64
        var pixels = [UInt8](repeating: 0, count: width * height * 4)
        guard let context = CGContext(
            data: &pixels, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else { return 0 }
        context.interpolationQuality = .none
        context.draw(cg, in: CGRect(x: 0, y: 0, width: width, height: height))
        var seen = Set<UInt32>()
        for index in stride(from: 0, to: pixels.count, by: 4) {
            seen.insert(UInt32(pixels[index]) << 16 | UInt32(pixels[index + 1]) << 8 | UInt32(pixels[index + 2]))
        }
        return seen.count
    }

    @Test func everyBannerDrawsOnThisDeviceInBothAppearances() throws {
        let device = UIDevice.current.userInterfaceIdiom == .pad ? "ipad" : "iphone"
        for scene in Self.scenes {
            let light = render(scene, dark: false)
            let dark = render(scene, dark: true)
            #expect(distinctColors(light) > 3, "\(scene.name) light has content")
            #expect(distinctColors(dark) > 3, "\(scene.name) dark has content")
            let png = try #require(light.pngData())
            let darkPng = try #require(dark.pngData())
            #expect(png != darkPng, "\(scene.name) changes with the appearance")
            Attachment.record(png, named: "render-\(device)-light-\(scene.name).png")
            Attachment.record(darkPng, named: "render-\(device)-dark-\(scene.name).png")
        }
    }
}
#endif
