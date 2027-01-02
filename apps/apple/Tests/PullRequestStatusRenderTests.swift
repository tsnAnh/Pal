import Foundation
import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI
import Testing

@testable import Pal

private let longText = String(repeating: "and rebuild every tax table for each sample branch ", count: 6)

private func item(_ number: Int, _ state: String, _ result: String) -> JSONValue {
    let run: JSONValue = ["run_id": 1, "name": .string("unit tests " + longText), "step": "Run tests", "result": .string(result)]
    return [
        "url": .string("https://git.example.test/sample-shop/storefront/pull/\(number)"), "access": "granted",
        "repo": .string("sample-shop/storefront-" + longText), "number": .int(number), "title": .string("Round the cart tax " + longText),
        "state": .string(state), "author": "sample-author", "head_branch": .string("fix/" + longText), "base_branch": "main",
        "additions": 12, "deletions": 3, "changed_files": 2,
        "checks": ["repo": "sample-shop/storefront", "head_sha": "a1b2c3d", "access": "granted", "complete": true, "runs": [run]],
    ]
}

@MainActor
private func loadedModel() async -> PullRequestStatusModel {
    let response: JSONValue = [
        "items": [item(1, "open", "failed"), item(2, "open", "running"), item(3, "merged", "passed")], "live": false,
        "fetched_at": "2027-01-02T09:42:00+07:00",
    ]
    let gateway = BotsGateway { _, _ in response }
    let client = PullRequestStatusClient(service: PullRequestStatusService(gateway: gateway), profile: "scout")
    let model = PullRequestStatusModel(profile: "scout", client: client)
    model.follow(sessionID: "s1")
    await model.load()
    return model
}

@MainActor
private func render(_ view: some View) -> CGImage? {
    let theme = PalTheme(mode: .dark, palette: AppearanceMode.dark.palette(systemScheme: .dark))
    let renderer = ImageRenderer(
        content: view
            .frame(width: 390)
            .background(Color.black)
            .environment(\.colorScheme, .dark)
            .environment(\.hermesTheme, theme)
            .environment(\.dynamicTypeSize, .accessibility3)
    )
    return renderer.cgImage
}

@MainActor
@Suite("Pull request status renders")
struct PullRequestStatusRenderTests {
    @Test func theGroupedCardDrawsLongTextAtAnAccessibilitySizeInTheDark() async throws {
        let model = await loadedModel()
        model.toggleDone()
        let card = PullRequestStatusCard(
            state: PullRequestCardState(
                content: .requests(model.board), isLive: model.isLive, updatedAt: model.updatedAt, isDoneExpanded: model.isDoneExpanded,
                selectedURL: model.board.rows.first?.id
            ),
            actions: PullRequestCardActions(open: { _ in }, toggleDone: {}, retry: {})
        )
        let image = try #require(render(card))
        #expect(image.width > 0)
        #expect(image.height > 0)
    }

    @Test func theDetailDrawsLongTextAtAnAccessibilitySizeInTheDark() async throws {
        let model = await loadedModel()
        let detail = PullRequestDetailContent(row: model.board.rows.first, isLive: model.isLive, updatedAt: model.updatedAt) {}
        let image = try #require(render(detail))
        #expect(image.width > 0)
        #expect(image.height > 0)
    }
}
