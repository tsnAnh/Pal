import Foundation
import Testing

@testable import PalBotProfile
@testable import PalProtocol
@testable import PalTransport

private func statusJSON(loggedIn: Bool = true, plan: String = "max", source: String = "token", installed: Bool = true) -> JSONValue {
    ["logged_in": .bool(loggedIn), "plan": .string(plan), "source": .string(source), "cli_available": .bool(installed)]
}

private func rpcError(_ code: Int) -> GatewayTransportError {
    .rpc(RPCError(code: code, message: "rejected"))
}

@Suite("Claude sign-in client")
struct ClaudeLoginTests {
    @Test("the token travels only in the set call, as the plain token field")
    func setTokenParams() async throws {
        let bots = ScriptedBots()
        bots.script("claude_login.status", statusJSON(loggedIn: false, plan: "", source: "none"))
        bots.script("claude_login.set_token", statusJSON())
        bots.script("claude_login.clear", statusJSON(loggedIn: false, plan: "", source: "none"))
        let client = ClaudeLoginClient(gateway: bots.gateway)
        _ = try await client.status()
        let saved = try await client.setToken(SecretString("sk-ant-oat01-test-value"))
        _ = try await client.clear()
        #expect(bots.calls(to: "claude_login.status").first?.params == [:])
        #expect(bots.calls(to: "claude_login.clear").first?.params == [:])
        #expect(bots.calls(to: "claude_login.set_token").first?.params == ["token": "sk-ant-oat01-test-value"])
        #expect(saved.isLoggedIn && saved.planName == "Max" && saved.canRemove)
        #expect(!"\(saved)".contains("sk-ant"))
    }

    @Test("status reads the source and whether Claude Code is installed")
    func decoding() async throws {
        let bots = ScriptedBots()
        bots.script("claude_login.status", statusJSON(plan: "pro", source: "cli"))
        bots.script("claude_login.status", statusJSON(loggedIn: false, plan: "", source: "none", installed: false))
        let client = ClaudeLoginClient(gateway: bots.gateway)
        let own = try await client.status()
        #expect(own.source == .claudeCode && !own.canRemove && own.planName == "Pro")
        let missing = try await client.status()
        #expect(!missing.isLoggedIn && !missing.isClaudeCodeInstalled && missing.planName == nil)
    }

    @Test("each gateway refusal maps to its own failure and an unreadable answer is unavailable")
    func failures() async throws {
        let cases: [(Int, ClaudeLoginFailure)] = [
            (4101, .notAToken), (4102, .rejected), (4104, .claudeCodeMissing),
            (4403, .ownerOnly), (-32601, .unsupported),
        ]
        for (code, expected) in cases {
            let bots = ScriptedBots()
            bots.script("claude_login.set_token") { _ in throw rpcError(code) }
            await #expect(throws: expected) {
                _ = try await ClaudeLoginClient(gateway: bots.gateway).setToken(SecretString("sk-ant-oat01-x"))
            }
        }
        let broken = ScriptedBots()
        broken.script("claude_login.set_token") { _ in throw rpcError(5103) }
        do {
            _ = try await ClaudeLoginClient(gateway: broken.gateway).setToken(SecretString("sk-ant-oat01-x"))
            Issue.record("expected a failure")
        } catch let failure as ClaudeLoginFailure {
            #expect(failure.fault?.code == 5103 && failure.fault?.method == "claude_login.set_token")
        }
        let garbled = ScriptedBots()
        garbled.script("claude_login.status", ["unexpected": true])
        await #expect(throws: ClaudeLoginFailure.unavailable) {
            _ = try await ClaudeLoginClient(gateway: garbled.gateway).status()
        }
    }
}
