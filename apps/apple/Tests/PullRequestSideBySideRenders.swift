import Foundation
import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI
import Testing

@testable import Pal

#if os(iOS)
import UIKit
#else
import AppKit
#endif

private let shop = "vidu-cuahang/ung-dung-ban-hang"
private let docs = "vidu-cuahang/tai-lieu"
private let failingURL = "https://github.com/\(shop)/pull/214"

private func run(_ id: Int, _ name: String, _ result: String, step: String? = nil) -> JSONValue {
    ["run_id": .string(String(id)), "name": .string(name), "step": step.map(JSONValue.string) ?? .null, "result": .string(result),
     "log_ref": .null]
}

private func pull(
    _ repo: String, _ number: Int, _ title: String, state: String, author: String, branch: String,
    changes: (Int, Int, Int), runs: [JSONValue], mergedAt: String? = nil, closedAt: String? = nil
) -> JSONValue {
    [
        "url": .string("https://github.com/\(repo)/pull/\(number)"), "access": "granted", "repo": .string(repo),
        "number": .int(number), "title": .string(title), "state": .string(state), "author": .string(author),
        "head_branch": .string(branch), "base_branch": "main", "additions": .int(changes.0), "deletions": .int(changes.1),
        "changed_files": .int(changes.2), "merged_at": mergedAt.map(JSONValue.string) ?? .null,
        "closed_at": closedAt.map(JSONValue.string) ?? .null,
        "checks": ["repo": .string(repo), "head_sha": "a1b2c3d", "access": "granted", "complete": true, "runs": .array(runs)],
    ]
}

private let fixture: JSONValue = [
    "live": true, "fetched_at": "2027-01-02T02:42:00+00:00",
    "items": [
        pull(shop, 214, "Sửa làm tròn thuế ở giỏ hàng", state: "open", author: "linh-vidu", branch: "sua/lam-tron-thue",
             changes: (128, 37, 6), runs: [
                 run(1, "kiem-thu (python 3.11)", "failed", step: "Chạy kiểm thử"),
                 run(2, "kiem-thu (python 3.12)", "failed", step: "Chạy kiểm thử"),
                 run(3, "kiem-thu (python 3.13)", "failed", step: "Chạy kiểm thử"),
                 run(4, "lint-web", "failed", step: "Kiểm tra định dạng"), run(5, "dong-goi", "failed", step: "Đóng gói"),
                 run(6, "bao-mat", "passed"), run(7, "tai-lieu", "passed"),
             ]),
        pull(shop, 215, "Thêm bộ lọc đơn theo ngày", state: "open", author: "minh-vidu", branch: "them/loc-theo-ngay",
             changes: (302, 11, 9), runs: [
                 run(11, "kiem-thu", "passed"), run(12, "lint-web", "passed"), run(13, "dong-goi", "passed"),
                 run(14, "bao-mat", "running"), run(15, "tai-lieu", "running"),
             ]),
        pull(shop, 216, "Thử giao diện thanh toán mới", state: "draft", author: "an-vidu", branch: "thu/thanh-toan",
             changes: (77, 5, 3), runs: []),
        pull(docs, 91, "Bổ sung câu hỏi thường gặp về giao hàng", state: "open", author: "minh-vidu", branch: "tai-lieu/hoi-dap",
             changes: (63, 4, 2), runs: [run(21, "a", "passed"), run(22, "b", "passed"), run(23, "c", "passed"), run(24, "d", "passed")]),
        pull(shop, 209, "Đổi biểu tượng giỏ hàng", state: "merged", author: "an-vidu", branch: "doi/bieu-tuong",
             changes: (14, 14, 2), runs: [run(31, "kiem-thu", "passed")], mergedAt: "2026-12-30T08:10:00+00:00"),
        pull(docs, 88, "Viết lại hướng dẫn đổi trả", state: "closed", author: "linh-vidu", branch: "tai-lieu/doi-tra",
             changes: (40, 92, 1), runs: [run(41, "kiem-thu", "passed")], closedAt: "2026-12-29T04:24:00+00:00"),
    ],
]

@MainActor
private func loadedModel() async -> PullRequestStatusModel {
    let gateway = BotsGateway { _, _ in fixture }
    let client = PullRequestStatusClient(service: PullRequestStatusService(gateway: gateway), profile: "atlas")
    let model = PullRequestStatusModel(profile: "atlas", client: client)
    model.follow(sessionID: "s1")
    await model.load()
    model.toggleDone()
    return model
}

private func theme(dark: Bool) -> PalTheme {
    dark
        ? PalTheme(mode: .dark, palette: AppearanceMode.dark.palette(systemScheme: .dark))
        : PalTheme(mode: .light, palette: AppearanceMode.light.palette(systemScheme: .light))
}

private func outputDirectory() throws -> URL {
    let path = try #require(ProcessInfo.processInfo.environment["PR_RENDER_DIR"], "PR_RENDER_DIR not set")
    let url = URL(fileURLWithPath: path, isDirectory: true)
    try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}

private struct ChatPane: View {
    let model: PullRequestStatusModel
    let selectedURL: String?
    let open: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text(verbatim: "Đây là các pull request tôi đang theo dõi.")
                    .hermesText(.chatBody)
                    .padding(.horizontal, ChatMetrics.bubbleHorizontalPadding)
                    .padding(.vertical, ChatMetrics.bubbleVerticalPadding)
                    .background(PalTokens.agentBubble, in: RoundedRectangle(cornerRadius: ChatMetrics.bubbleRadius, style: .continuous))
                    .padding(.horizontal, ChatMetrics.edgeMargin)
                PullRequestStatusCard(
                    state: PullRequestCardState(
                        content: .requests(model.board), isLive: model.isLive, updatedAt: model.updatedAt,
                        isDoneExpanded: model.isDoneExpanded, selectedURL: selectedURL
                    ),
                    actions: PullRequestCardActions(open: { _ in }, toggleDone: {}, retry: {})
                )
            }
            .padding(.vertical, 16)
        }
        .task { open() }
    }
}

#if os(iOS)
private struct PadChat: View {
    let model: PullRequestStatusModel
    @Environment(PullRequestInspection.self) private var inspection: PullRequestInspection?

    var body: some View {
        ChatPane(model: model, selectedURL: inspection?.highlightedURL(for: model)) {
            inspection?.open(PullRequestSelection(botName: "atlas", model: model, url: failingURL))
        }
        .navigationTitle("Atlas")
        .navigationBarTitleDisplayMode(.inline)
    }
}

private struct PadShell: View {
    let model: PullRequestStatusModel

    var body: some View {
        NavigationSplitView {
            List {
                Text(verbatim: "Atlas")
                Text(verbatim: "Nova")
            }
            .navigationTitle("Pal")
        } detail: {
            NavigationStack {
                PadChat(model: model).pullRequestPresentation()
            }
        }
        .navigationSplitViewStyle(.balanced)
        .environment(\.usesSplitNavigation, true)
    }
}

private func mark(_ line: String) {
    guard let dir = try? outputDirectory() else { return }
    let url = dir.appending(path: "progress.txt")
    let text = "\(Date().formatted(.iso8601)) \(line)\n"
    if let handle = try? FileHandle(forWritingTo: url) {
        handle.seekToEndOfFile()
        handle.write(Data(text.utf8))
        try? handle.close()
    } else {
        try? Data(text.utf8).write(to: url)
    }
}

@MainActor
private func capture<Root: View>(_ root: Root, dark: Bool, name: String, landscape: Bool = false) async throws {
    mark("\(name): start")
    let scene = try #require(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
    if landscape {
        scene.requestGeometryUpdate(.iOS(interfaceOrientations: .landscapeRight)) { error in mark("\(name): rotate \(error)") }
        try await Task.sleep(for: .seconds(2))
    }
    mark("\(name): scene \(scene.coordinateSpace.bounds.size) state \(scene.activationState.rawValue)")
    let window = UIWindow(windowScene: scene)
    window.frame = scene.coordinateSpace.bounds
    window.overrideUserInterfaceStyle = dark ? .dark : .light
    window.rootViewController = UIHostingController(rootView: root.environment(\.hermesTheme, theme(dark: dark)))
    window.makeKeyAndVisible()
    mark("\(name): visible")
    try await Task.sleep(for: .seconds(4))
    mark("\(name): settled")
    let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
        _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: false)
    }
    try #require(image.pngData()).write(to: try outputDirectory().appending(path: name))
    mark("\(name): written")
    window.isHidden = true
}

private struct PadSplitOnly: View {
    let model: PullRequestStatusModel

    var body: some View {
        NavigationSplitView {
            List {
                Text(verbatim: "Atlas")
                Text(verbatim: "Nova")
            }
            .navigationTitle("Pal")
        } detail: {
            NavigationStack {
                ChatPane(model: model, selectedURL: failingURL) {}
                    .navigationTitle("Atlas")
                    .navigationBarTitleDisplayMode(.inline)
            }
        }
        .navigationSplitViewStyle(.balanced)
    }
}

@MainActor
@Suite("Pull request side by side renders", .serialized)
struct PullRequestSideBySideRenders {
    @Test(.timeLimit(.minutes(1))) func iPadDetailOnly() async throws {
        try #require(UIDevice.current.userInterfaceIdiom == .pad)
        let model = await loadedModel()
        mark("detail: loaded \(model.board.rows.count)")
        try await capture(
            PullRequestDetailStack(model: model, url: failingURL) {}.frame(width: 400),
            dark: false, name: "ipad-detail-only-light.png"
        )
    }

    @Test(.timeLimit(.minutes(1))) func iPadSplitWithoutInspector() async throws {
        try #require(UIDevice.current.userInterfaceIdiom == .pad)
        let model = await loadedModel()
        try await capture(PadSplitOnly(model: model), dark: false, name: "ipad-split-no-inspector-light.png")
    }

    @Test(.timeLimit(.minutes(1))) func iPadSplitLight() async throws {
        try #require(UIDevice.current.userInterfaceIdiom == .pad)
        let model = await loadedModel()
        try await capture(PadShell(model: model), dark: false, name: "ipad-split-light.png")
    }

    @Test(.timeLimit(.minutes(1))) func iPadSplitDark() async throws {
        try #require(UIDevice.current.userInterfaceIdiom == .pad)
        let model = await loadedModel()
        try await capture(PadShell(model: model), dark: true, name: "ipad-split-dark.png")
    }

    @Test(.timeLimit(.minutes(1))) func iPadSplitLandscapeLight() async throws {
        try #require(UIDevice.current.userInterfaceIdiom == .pad)
        let model = await loadedModel()
        try await capture(PadShell(model: model), dark: false, name: "ipad-split-landscape-light.png", landscape: true)
    }

    @Test(.timeLimit(.minutes(1))) func iPadSplitLandscapeDark() async throws {
        try #require(UIDevice.current.userInterfaceIdiom == .pad)
        let model = await loadedModel()
        try await capture(PadShell(model: model), dark: true, name: "ipad-split-landscape-dark.png", landscape: true)
    }
}
#else
private struct MacWindow: View {
    let model: PullRequestStatusModel

    var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                Text(verbatim: "Atlas").padding(8).frame(maxWidth: .infinity, alignment: .leading)
                    .background(PalTokens.selected, in: .rect(cornerRadius: 10))
                Text(verbatim: "Nova").padding(8)
                Spacer()
            }
            .padding(12)
            .frame(width: 220)
            .background(PalTokens.sidebar)
            ChatPane(model: model, selectedURL: failingURL) {}
                .frame(maxWidth: .infinity)
                .background(PalTokens.content)
            MacPullRequestPane(selection: PullRequestSelection(botName: "atlas", model: model, url: failingURL)) {}
                .frame(width: 360)
        }
    }
}

@MainActor
private func snapshot(dark: Bool, name: String) async throws {
    let model = await loadedModel()
    let size = NSRect(x: 0, y: 0, width: 1160, height: 760)
    let hosting = NSHostingView(rootView: MacWindow(model: model)
        .environment(\.hermesTheme, theme(dark: dark))
        .environment(\.colorScheme, dark ? .dark : .light))
    hosting.frame = size
    let window = NSWindow(contentRect: size, styleMask: [.titled], backing: .buffered, defer: false)
    window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
    window.contentView = hosting
    window.orderFrontRegardless()
    try await Task.sleep(for: .seconds(3))
    hosting.layoutSubtreeIfNeeded()
    let rep = try #require(hosting.bitmapImageRepForCachingDisplay(in: hosting.bounds))
    hosting.cacheDisplay(in: hosting.bounds, to: rep)
    try #require(rep.representation(using: .png, properties: [:])).write(to: try outputDirectory().appending(path: name))
    window.orderOut(nil)
}

@MainActor
@Suite("Pull request side by side renders", .serialized)
struct PullRequestSideBySideRenders {
    @Test func macDetailsPaneLight() async throws {
        try await snapshot(dark: false, name: "mac-details-light.png")
    }

    @Test func macDetailsPaneDark() async throws {
        try await snapshot(dark: true, name: "mac-details-dark.png")
    }
}
#endif
