import Foundation
import PalBotProfile
import PalDesign
import PalProtocol
import Synchronization
import SwiftUI
import Testing

@testable import Pal

private let shotsRoot = URL(fileURLWithPath: "/tmp/pal-shots")
private let base: TimeInterval = 1_798_675_200
private let hcm = TimeZone(identifier: "Asia/Ho_Chi_Minh")!
private let vi = Locale(identifier: "vi_VN")
private let longTail = " — bao gồm cả đơn đặt trước, đơn đổi trả và các chi nhánh mới mở ở khu vực miền Trung – Tây Nguyên trong đợt khuyến mãi cuối năm"
private let longWhy = " Chi tiết giả lập: yêu cầu https://du-lieu.vidu.invalid/api/v1/don-hang?chi_nhanh=mien-trung-tay-nguyen&trang=1&kich_thuoc=500&sap_xep=ngay_tao_giam_dan bị từ chối liên tiếp; lượt chạy tiếp theo vẫn theo lịch."

@MainActor
private var platformName: String {
    #if os(macOS)
    "mac"
    #else
    UIDevice.current.userInterfaceIdiom == .pad ? "ipad" : "iphone"
    #endif
}

private enum History: Sendable {
    case runs
    case hang
    case refuse(BotsError)
}

private struct Fixture {
    let routine: Routine
    let runs: [RoutineRun]
    let outputs: [String: String]
}

private func at(_ offset: TimeInterval) -> Date { Date(timeIntervalSince1970: base + offset) }

private func fixtures(long: Bool, partial: Bool) -> [Fixture] {
    let day: TimeInterval = 86_400
    let title = "Bản tin đơn hàng buổi sáng" + (long ? longTail : "")
    let morning = Routine(id: "r1", title: title, scheduleText: "Hằng ngày lúc 07:00", timeZoneID: "Asia/Ho_Chi_Minh", isEnabled: true)
    let tokyo = Routine(id: "r2", title: "Kiểm tra máy chủ kho Tokyo", scheduleText: "Mỗi giờ, phút 15", timeZoneID: "Asia/Tokyo", isEnabled: true)
    let why = "Không đọc được bảng đơn hàng: máy chủ dữ liệu thử nghiệm trả về lỗi 503 sau 3 lần thử." + (long ? longWhy : "")
    func run(_ id: String, _ outcome: RoutineRunOutcome, _ when: Date, _ took: TimeInterval, output: Bool = false) -> RoutineRun {
        RoutineRun(id: id, outcome: outcome, scheduledAt: when, startedAt: when.addingTimeInterval(2), duration: took, hasOutput: output)
    }
    let morningRuns = [
        run("a1", .failed(reason: partial ? nil : why), at(0), 42),
        run("a2", .sent, at(-day), 68, output: true),
        run("a3", .silent, at(-2 * day), 19),
        run("a4", .sent, at(-3 * day), 57, output: true),
    ]
    let tokyoRuns = [
        run("b1", .silent, at(8_100), 6),
        run("b2", .silent, at(4_500), 5),
        run("b3", .failed(reason: "Hết thời gian chờ (30 giây) khi gọi máy chủ kho giả lập."), at(900), 30),
    ]
    let result = "Đã gửi tóm tắt 14 đơn mới vào trò chuyện." + (long ? longTail : "")
    return [
        Fixture(routine: morning, runs: morningRuns, outputs: ["a2": result, "a4": "Đã gửi tóm tắt 9 đơn mới vào trò chuyện."]),
        Fixture(routine: tokyo, runs: tokyoRuns, outputs: [:]),
    ]
}

@MainActor
private func runsModel(_ fixture: Fixture, history: History, cache: SurfaceCache? = nil) -> RoutineRunsModel {
    let runs = fixture.runs
    let outputs = fixture.outputs
    return RoutineRunsModel(
        routine: fixture.routine,
        botName: "atlas",
        clock: RoutineRunClock(routineZoneID: fixture.routine.timeZoneID, viewerZone: hcm, locale: vi),
        cache: cache,
        now: { at(9_720) },
        history: {
            switch history {
            case .runs: return runs
            case .hang:
                try await Task.sleep(for: .seconds(120))
                return runs
            case .refuse(let error): throw error
            }
        },
        output: { id in
            guard let text = outputs[id] else { throw RoutineRunOutputError.notKept }
            return RoutineRunOutput(text: text, truncated: false)
        }
    )
}

@MainActor
private struct Stage {
    let name: String
    #if os(macOS)
    let window: NSWindow
    #else
    let window: UIWindow
    #endif

    init(name: String, dark: Bool, large: Bool, size: CGSize, @ViewBuilder content: () -> some View) throws {
        self.name = "\(platformName)-\(name)-\(dark ? "dark" : "light")\(large ? "-large" : "")"
        let root = content()
            .hermesTheme(mode: dark ? .dark : .light)
            .environment(\.dynamicTypeSize, large ? .accessibility3 : .large)
            .environment(\.locale, vi)
            .environment(\.timeZone, hcm)
        #if os(macOS)
        NSApp.setActivationPolicy(.regular)
        NSApp.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        let screen = try #require(NSScreen.main)
        let fitted = CGSize(width: min(size.width, screen.visibleFrame.width - 40), height: min(size.height, screen.visibleFrame.height - 40))
        let window = NSWindow(contentRect: CGRect(origin: .zero, size: fitted), styleMask: [.titled, .closable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.contentViewController = NSHostingController(
            rootView: root.frame(width: fitted.width, height: fitted.height).background(PalTokens.content)
                .environment(\.colorScheme, dark ? .dark : .light)
        )
        window.setContentSize(fitted)
        window.setFrameOrigin(CGPoint(x: screen.visibleFrame.minX + 20, y: screen.visibleFrame.minY + 10))
        window.level = .floating
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        self.window = window
        #else
        let host = UIHostingController(rootView: root)
        host.overrideUserInterfaceStyle = dark ? .dark : .light
        let scene = try #require(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = dark ? .dark : .light
        window.rootViewController = host
        window.makeKeyAndVisible()
        self.window = window
        #endif
    }

    func close() {
        #if os(macOS)
        window.close()
        #else
        window.isHidden = true
        #endif
    }

    func shot(after delay: Duration = .seconds(2)) async throws {
        try await Task.sleep(for: delay)
        let requests = shotsRoot.appending(path: "requests")
        let directory = shotsRoot.appending(path: platformName)
        try FileManager.default.createDirectory(at: requests, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let file = directory.appending(path: "\(name).png")
        #if os(macOS)
        let frame = window.frame
        let height = try #require(NSScreen.screens.first).frame.height
        let region = "\(Int(frame.minX)),\(Int(height - frame.maxY)),\(Int(frame.width)),\(Int(frame.height))"
        #else
        let region = "-"
        #endif
        let request = requests.appending(path: "\(name).req")
        try "\(region) \(file.path)\n".write(to: request, atomically: true, encoding: .utf8)
        let done = request.appendingPathExtension("done")
        for _ in 0 ..< 300 where !FileManager.default.fileExists(atPath: done.path) {
            try await Task.sleep(for: .milliseconds(100))
        }
        #expect(FileManager.default.fileExists(atPath: file.path), "\(name) was not captured")
    }
}

private enum Scene: String, CaseIterable {
    case list = "00-list"
    case normal = "01-history"
    case tokyo = "02-history-tokyo"
    case loading = "03-loading"
    case empty = "04-never-run"
    case error = "05-load-error"
    case stale = "06-stale"
    case revoked = "07-revoked"
    case partial = "08-missing-reason"
    case long = "09-long-text"

    static let large: Set<Scene> = [.list, .normal, .tokyo, .long]
}

private enum DetailScene: String, CaseIterable {
    case sent = "20-detail-sent"
    case silent = "21-detail-silent"
    case failed = "22-detail-failed"
    case partial = "23-detail-missing-reason"
    case tokyo = "24-detail-your-time"
    case long = "25-detail-long"

    static let large: Set<DetailScene> = [.sent, .failed, .tokyo]
}

@MainActor
@Suite("Routine run history screens render", .serialized)
struct RoutineRunsScreensRender {
    init() {
        NSTimeZone.default = hcm
    }

    private var splits: Bool { platformName != "iphone" }

    private var listSize: CGSize { platformName == "mac" ? CGSize(width: 1160, height: 760) : CGSize(width: 1040, height: 800) }

    private func routinesModel(_ list: [Routine]) throws -> RoutinesModel {
        let connection = try rebuildRoster().connection
        return RoutinesModel(botName: "atlas", services: BotsServices(connection: connection), offerFeed: ScriptedOffers([]).feed()) { list }
    }

    @ViewBuilder
    private func pushed(_ content: some View) -> some View {
        #if os(macOS)
        content
        #else
        NavigationStack {
            Color.clear.navigationDestination(isPresented: .constant(true)) { content }
        }
        #endif
    }

    @ViewBuilder
    private func hosted(_ content: some View) -> some View {
        #if os(macOS)
        content
        #else
        NavigationStack { content }
        #endif
    }

    private func setup(_ scene: Scene) async -> (fixtures: [Fixture], make: (Fixture) -> RoutineRunsModel) {
        let all = fixtures(long: scene == .long, partial: scene == .partial)
        let ordered = scene == .tokyo ? Array(all.reversed()) : all
        switch scene {
        case .loading: return (ordered, { runsModel($0, history: .hang) })
        case .empty: return (ordered, { runsModel(Fixture(routine: $0.routine, runs: [], outputs: [:]), history: .runs) })
        case .error: return (ordered, { runsModel($0, history: .refuse(.unavailable)) })
        case .revoked: return (ordered, { runsModel($0, history: .refuse(.permissionDenied)) })
        case .stale:
            let root = FileManager.default.temporaryDirectory.appending(path: "routine-runs-render-\(UUID().uuidString)", directoryHint: .isDirectory)
            let cache = SurfaceCache(store: CacheStore(root: root), account: { "render|me" })
            for fixture in ordered { await runsModel(fixture, history: .runs, cache: cache).load() }
            return (ordered, { runsModel($0, history: .refuse(.unavailable), cache: cache) })
        case .list, .normal, .tokyo, .partial, .long: return (ordered, { runsModel($0, history: .runs) })
        }
    }

    @Test(arguments: [(false, false), (true, false), (false, true), (true, true)])
    func history(dark: Bool, large: Bool) async throws {
        for scene in Scene.allCases where !large || Scene.large.contains(scene) {
            let (ordered, make) = await setup(scene)
            RoutineRunsRender.make = { routine in make(ordered.first { $0.routine.id == routine.id } ?? ordered[0]) }
            defer { RoutineRunsRender.make = nil }
            let routines = try routinesModel(ordered.map(\.routine))
            let stage: Stage
            if splits || scene == .list {
                stage = try Stage(name: scene.rawValue, dark: dark, large: large, size: listSize) { hosted(RoutinesView(model: routines)) }
            } else {
                let model = make(ordered[0])
                stage = try Stage(name: scene.rawValue, dark: dark, large: large, size: listSize) { pushed(RoutineRunsScreen(model: model)) }
            }
            try await stage.shot(after: scene == .loading ? .seconds(7) : .seconds(3))
            stage.close()
        }
    }

    @Test(arguments: [(false, false), (true, false), (false, true), (true, true)])
    func details(dark: Bool, large: Bool) async throws {
        for scene in DetailScene.allCases where !large || DetailScene.large.contains(scene) {
            let all = fixtures(long: scene == .long, partial: scene == .partial)
            let fixture = scene == .tokyo ? all[1] : all[0]
            let runID = switch scene {
            case .sent, .long: "a2"
            case .silent: "a3"
            case .failed, .partial: "a1"
            case .tokyo: "b3"
            }
            let model = runsModel(fixture, history: .runs)
            await model.load()
            let size = platformName == "mac" ? CGSize(width: 640, height: 720) : listSize
            let stage = try Stage(name: scene.rawValue, dark: dark, large: large, size: size) {
                RoutineRunDetail(model: model, runID: runID) {}
            }
            try await stage.shot(after: .seconds(3))
            stage.close()
        }
    }
}
