// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "PalKit",
    platforms: [.iOS("26.0"), .macOS("15.0")],
    products: [
        .library(name: "PalProtocol", targets: ["PalProtocol"]),
        .library(name: "PalDiagnostics", targets: ["PalDiagnostics"]),
        .library(name: "PalBlackBox", targets: ["PalBlackBox"]),
        .library(name: "PalReport", targets: ["PalReport"]),
        .library(name: "PalCrash", targets: ["PalCrash"]),
        .library(name: "PalREST", targets: ["PalREST"]),
        .library(name: "PalAuth", targets: ["PalAuth"]),
        .library(name: "PalTransport", targets: ["PalTransport"]),
        .library(name: "PalPush", targets: ["PalPush"]),
        .library(name: "PalClient", targets: ["PalClient"]),
        .library(name: "PalChat", targets: ["PalChat"]),
        .library(name: "PalRoster", targets: ["PalRoster"]),
        .library(name: "PalBotProfile", targets: ["PalBotProfile"]),
        .library(name: "PalRFB", targets: ["PalRFB"]),
        .library(name: "PalDevice", targets: ["PalDevice"]),
        .library(name: "PalConnect", targets: ["PalConnect"]),
        .library(name: "PalSettings", targets: ["PalSettings"]),
        .library(name: "PalKanban", targets: ["PalKanban"]),
        .library(name: "PalLocalEngine", targets: ["PalLocalEngine"]),
    ],
    dependencies: [
        .package(url: "https://github.com/kstenerud/KSCrash", exact: "2.6.1"),
    ],
    targets: [
        .target(name: "PalProtocol", dependencies: ["PalDiagnostics", "PalBlackBox"]),
        .target(name: "PalDiagnostics"),
        .target(name: "PalBlackBox", dependencies: ["PalDiagnostics"]),
        .target(name: "PalReport", dependencies: ["PalProtocol", "PalBlackBox", "PalTransport"]),
        .target(
            name: "PalCrash",
            dependencies: ["PalBlackBox", "PalDiagnostics", .product(name: "Recording", package: "KSCrash")]
        ),
        .target(name: "PalREST", dependencies: ["PalProtocol", "PalDiagnostics"]),
        .target(name: "PalAuth", dependencies: ["PalREST", "PalDiagnostics"]),
        .target(name: "PalTransport", dependencies: ["PalProtocol", "PalDiagnostics"]),
        .target(name: "PalPush"),
        .target(
            name: "PalClient",
            dependencies: ["PalProtocol", "PalDiagnostics", "PalREST", "PalAuth", "PalTransport", "PalPush"]
        ),
        .target(
            name: "PalChat",
            dependencies: [
                "PalProtocol", "PalDiagnostics", "PalBlackBox", "PalTransport", "PalClient", "PalREST", "PalAuth",
            ]
        ),
        .target(name: "PalRoster", dependencies: ["PalProtocol", "PalDiagnostics", "PalTransport"]),
        .target(name: "PalBotProfile", dependencies: ["PalProtocol", "PalDiagnostics", "PalTransport", "PalRoster"]),
        .target(name: "PalRFB", dependencies: ["PalDiagnostics"]),
        .target(name: "PalProcess"),
        .target(name: "PalDevice", dependencies: ["PalProtocol", "PalDiagnostics", "PalTransport", "PalProcess"]),
        .target(name: "PalLocalEngine", dependencies: ["PalProcess", "PalREST", "PalAuth"]),
        .target(
            name: "PalConnect",
            dependencies: ["PalProtocol", "PalDiagnostics", "PalTransport", "PalAuth"]
        ),
        .target(name: "PalSettings", dependencies: ["PalProtocol", "PalTransport"]),
        .target(name: "PalKanban", dependencies: ["PalProtocol", "PalTransport"]),
        .testTarget(
            name: "PalKitTests",
            dependencies: [
                "PalProtocol", "PalDiagnostics", "PalBlackBox", "PalREST", "PalAuth", "PalTransport", "PalPush", "PalClient",
                "PalChat", "PalRoster", "PalBotProfile", "PalRFB", "PalDevice", "PalConnect", "PalSettings", "PalKanban",
                "PalProcess", "PalLocalEngine", "PalReport",
            ]
        ),
    ],
    swiftLanguageModes: [.v6]
)
