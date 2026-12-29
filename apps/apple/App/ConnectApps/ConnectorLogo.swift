import PalConnect
import PalDesign
import SwiftUI
#if canImport(UIKit)
import UIKit
#else
import AppKit
#endif

@MainActor
final class ConnectorLogoCache {
    static let shared = ConnectorLogoCache { name in
        #if canImport(UIKit)
        UIImage(named: name) != nil
        #else
        NSImage(named: name) != nil
        #endif
    }

    private let exists: (String) -> Bool
    private var known: [String: Bool] = [:]
    private(set) var lookups = 0

    init(exists: @escaping (String) -> Bool) {
        self.exists = exists
    }

    func hasImage(named name: String) -> Bool {
        if let cached = known[name] { return cached }
        lookups += 1
        let found = exists(name)
        known[name] = found
        return found
    }
}

@MainActor
enum ConnectorLogo {
    static let namespace = "ConnectorLogos"

    static func assetName(_ id: String) -> String { "\(namespace)/\(id)" }
}

struct ConnectorLogoTile: View {
    let app: ConnectApp
    var size = ConnectMetrics.sourceTileSize
    var radius = ConnectRowMetrics.tileRadius

    var body: some View {
        switch app.tileMark {
        case .logo(let id):
            let name = ConnectorLogo.assetName(id)
            ConnectTile(size: size, radius: radius) { sourceRadius in
                BrandLogoTile(
                    asset: ConnectorLogoCache.shared.hasImage(named: name) ? name : nil,
                    monogram: BrandMonogram.initials(from: app.name), size: .connector
                )
                .cornerRadius(sourceRadius)
            }
        case .puzzle:
            ConnectGlyphTile(size: size, radius: radius)
        }
    }
}

extension ConnectorLogoTile {
    static func row(_ app: ConnectApp) -> ConnectorLogoTile {
        ConnectorLogoTile(app: app, size: ConnectMetrics.tileSize, radius: ConnectMetrics.tileRadius)
    }
}

struct ConnectGlyphTile: View {
    var size = ConnectMetrics.tileSize
    var radius = ConnectMetrics.tileRadius

    var body: some View {
        ConnectTile(size: size, radius: radius) { sourceRadius in
            BrandLogoTile(symbol: PluginGlyphTile.symbol, size: .connector).cornerRadius(sourceRadius)
        }
    }
}

struct ConnectorServiceTile: View {
    let service: String?
    let name: String
    var size = ConnectMetrics.sourceTileSize
    var radius = ConnectRowMetrics.tileRadius

    private var asset: String? {
        guard let service else { return nil }
        let asset = ConnectorLogo.assetName(service.replacingOccurrences(of: "_mcp", with: ""))
        return ConnectorLogoCache.shared.hasImage(named: asset) ? asset : nil
    }

    var body: some View {
        ConnectTile(size: size, radius: radius) { sourceRadius in
            BrandLogoTile(asset: asset, monogram: BrandMonogram.initials(from: name), size: .connector)
                .cornerRadius(sourceRadius)
        }
        .accessibilityHidden(true)
    }
}
