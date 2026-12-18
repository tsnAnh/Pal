// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "split-access",
    platforms: [.macOS("15.0")],
    products: [
        .executable(name: "split-access", targets: ["split-access"]),
    ],
    dependencies: [
        .package(url: "https://github.com/swiftlang/swift-syntax.git", exact: "604.0.0"),
        .package(
            url: "https://github.com/swiftlang/indexstore-db.git",
            revision: "64aa0b26913249c4e7c21d351a215fba02702003"
        ),
    ],
    targets: [
        .target(
            name: "SplitAccessEdit",
            dependencies: [
                .product(name: "SwiftSyntax", package: "swift-syntax"),
                .product(name: "SwiftParser", package: "swift-syntax"),
            ]
        ),
        .target(
            name: "SplitAccessIndex",
            dependencies: [
                "SplitAccessEdit",
                .product(name: "IndexStoreDB", package: "indexstore-db"),
            ]
        ),
        .executableTarget(
            name: "split-access",
            dependencies: ["SplitAccessEdit", "SplitAccessIndex"]
        ),
        .testTarget(
            name: "SplitAccessEditTests",
            dependencies: ["SplitAccessEdit"]
        ),
    ]
)
