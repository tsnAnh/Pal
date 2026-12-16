import Foundation
import Testing

@testable import PalBotProfile
@testable import PalProtocol
@testable import PalTransport

private func statusJSON(loggedIn: Bool = true, plan: String = "max", source: String = "token", installed: Bool = true) -> JSONValue {
    ["logged_in": .bool(loggedIn), "plan": .string(plan), "source": .string(source), "cli_available": .bool(installed)]
}

private func rpcError(_ code: Int) -> GatewayTransportError {
    .rpc(RPCError(code: code, message: "refused"))
}

@MainActor
private func model(_ bots: ScriptedBots) -> ClaudeLoginModel {
    ClaudeLoginModel(client: ClaudeLoginClient(gateway: bots.gateway))
}

@Suite("Claude sign-in model")
@MainActor
struct ClaudeLoginModelTests {
    @Test("each status maps to its screen state")
    func states() {
        func state(_ json: JSONValue) -> ClaudeLoginState { ClaudeLoginState(ClaudeLoginStatus(json)!) }
        #expect(state(statusJSON()) == .pastedToken)
        #expect(state(statusJSON(plan: "pro", source: "cli")) == .claudeCode)
        #expect(state(statusJSON(loggedIn: false, plan: "", source: "none")) == .notSignedIn)
        #expect(state(statusJSON(loggedIn: false, plan: "", source: "token")) == .notWorking)
        #expect(state(statusJSON(loggedIn: false, plan: "", source: "none", installed: false)) == .unavailable)
        #expect(ClaudeLoginState.pastedToken.canRemove && ClaudeLoginState.notWorking.canRemove)
        #expect(!ClaudeLoginState.claudeCode.canRemove && !ClaudeLoginState.notSignedIn.canRemove)
        #expect(ClaudeLoginState.unavailable.actionTitle == nil)
    }

    @Test("a refused token keeps the sheet open with its own message, and a good one closes it")
    func submitOutcomes() async {
        let bots = ScriptedBots()
        bots.script("claude_login.status", statusJSON(loggedIn: false, plan: "", source: "none"))
        bots.script("claude_login.set_token") { _ in throw rpcError(4101) }
        bots.script("claude_login.set_token") { _ in throw rpcError(4102) }
        bots.script("claude_login.set_token", statusJSON())
        let model = model(bots)
        await model.load()
        model.beginEntry()
        await model.submit("a")
        #expect(model.entry == .failed(ClaudeLoginCopy.notAToken))
        await model.submit("b")
        #expect(model.entry == .failed(ClaudeLoginCopy.rejected))
        await model.submit("c")
        #expect(model.entry == .closed && model.state == .pastedToken)
    }

    @Test("Claude Code missing during save closes the sheet on the unavailable state")
    func missingDuringSave() async {
        let bots = ScriptedBots()
        bots.script("claude_login.status", statusJSON(loggedIn: false, plan: "", source: "none"))
        bots.script("claude_login.set_token") { _ in throw rpcError(4104) }
        let model = model(bots)
        await model.load()
        model.beginEntry()
        await model.submit("a")
        #expect(model.entry == .closed && model.state == .unavailable)
    }

    @Test("a load failure shows the retry card, a failed removal keeps the state and shows a notice")
    func failures() async {
        let bots = ScriptedBots()
        bots.script("claude_login.status") { _ in throw rpcError(5103) }
        bots.script("claude_login.status", statusJSON())
        bots.script("claude_login.clear") { _ in throw rpcError(5103) }
        bots.script("claude_login.clear", statusJSON(loggedIn: false, plan: "", source: "none"))
        let model = model(bots)
        await model.load()
        #expect(model.phase == .failed)
        await model.retry()
        #expect(model.state == .pastedToken)
        await model.confirmRemoval()
        #expect(model.state == .pastedToken && model.notice == ClaudeLoginCopy.removeFailure)
        await model.confirmRemoval()
        #expect(model.state == .notSignedIn && model.notice == nil)
    }
}
