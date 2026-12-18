import Foundation
@testable import PalChat
import PalProtocol
import Testing

@MainActor
final class ManualFormClock {
    var now: Date

    init(_ now: Date = Date(timeIntervalSince1970: SecureFormFixture.expiry - 1800)) {
        self.now = now
    }

    func advance(_ seconds: TimeInterval) { now = now.addingTimeInterval(seconds) }
}

@MainActor
@Suite("Secure form model")
struct SecureFormModelTests {
    private let canary = "CANARY-pw-91c2"

    private func model(
        _ request: SecureFormRequest = SecureFormFixture.request(),
        clock: ManualFormClock = ManualFormClock()
    ) -> (SecureFormModel, ManualFormClock) {
        (SecureFormModel(request: request, clock: { clock.now }), clock)
    }

    private var loginRequest: SecureFormRequest {
        SecureFormFixture.request(kind: .credential, fields: [
            SecureFormField(id: "email", label: "Email", secret: false),
            SecureFormField(id: "pw", label: "Password", secret: true),
            SecureFormField(id: "code", label: "Recovery code", secret: true, optional: true),
        ])
    }

    @Test func secretFieldsStartMaskedAndRevealHidesAfterThirtySeconds() {
        let (form, clock) = model()
        #expect(!form.isRevealed("key"))
        form.toggleReveal("key")
        #expect(form.isRevealed("key"))
        clock.advance(29)
        form.refresh()
        #expect(form.isRevealed("key"))
        clock.advance(1)
        #expect(!form.isRevealed("key"))
        form.refresh()
        #expect(!form.isRevealed("key"))
    }

    @Test func togglingTwiceHidesAgainAndPlainFieldsNeverReveal() {
        let (form, _) = model(loginRequest)
        form.toggleReveal("pw")
        #expect(form.isRevealed("pw"))
        form.toggleReveal("pw")
        #expect(!form.isRevealed("pw"))
        form.toggleReveal("email")
        #expect(!form.isRevealed("email"))
    }

    @Test func submitNeedsEveryRequiredFieldButNotTheOptionalOnes() {
        let (form, _) = model(loginRequest)
        #expect(!form.canSubmit)
        form.setText("ada@example.com", for: "email")
        #expect(!form.canSubmit)
        form.setText("   ", for: "pw")
        #expect(!form.canSubmit)
        form.setText(canary, for: "pw")
        #expect(form.canSubmit)
    }

    @Test func beginSubmitTrimsDropsEmptyOptionalsAndClearsTheFields() throws {
        let (form, _) = model(loginRequest)
        form.setText(" ada@example.com ", for: "email")
        form.setText("\(canary)\n", for: "pw")
        form.toggleReveal("pw")
        let submission = try #require(form.beginSubmit())
        #expect(submission.values["email"]?.reveal() == "ada@example.com")
        #expect(submission.values["pw"]?.reveal() == canary)
        #expect(submission.values["code"] == nil)
        #expect(submission.providedFieldIDs == ["email", "pw"])
        #expect(form.phase == .sending)
        #expect(form.text(for: "pw").isEmpty && form.text(for: "email").isEmpty)
        #expect(!form.isRevealed("pw"))
        #expect(!"\(submission.values)".contains(canary))
    }

    @Test func aSecondSubmitWhileSendingIsRefused() {
        let (form, _) = model()
        form.setText("re_abc", for: "key")
        #expect(form.beginSubmit() != nil)
        #expect(form.beginSubmit() == nil)
        #expect(!form.canSubmit)
    }

    @Test func submittedClearsEverythingAndEndsTheForm() {
        let (form, _) = model()
        form.setText("re_abc", for: "key")
        _ = form.beginSubmit()
        form.finishSubmit(.submitted)
        #expect(form.phase == .submitted && form.phase.isTerminal)
        #expect(form.text(for: "key").isEmpty)
        form.setText("again", for: "key")
        #expect(form.text(for: "key").isEmpty)
    }

    @Test func aFailedSubmitKeepsTheFormOpenAndRestoresWhatWasTyped() throws {
        let (form, _) = model()
        form.setText("re_abc", for: "key")
        _ = form.beginSubmit()
        form.finishSubmit(.failed)
        guard case .error(let message) = form.phase else {
            Issue.record("expected an error phase")
            return
        }
        #expect(!message.isEmpty)
        #expect(form.text(for: "key") == "re_abc")
        #expect(form.canSubmit)
        form.setText("re_def", for: "key")
        #expect(form.phase == .editing)
        let retry = try #require(form.beginSubmit())
        #expect(retry.values["key"]?.reveal() == "re_def")
    }

    @Test func aThrownSubmitBehavesLikeAFailedOne() {
        let (form, _) = model()
        form.setText("re_abc", for: "key")
        _ = form.beginSubmit()
        form.submitThrew()
        #expect(form.phase.acceptsInput)
        #expect(form.text(for: "key") == "re_abc")
    }

    @Test func expiredAndAlreadyResolvedResultsClearTheValues() {
        for status in [SecureFormSubmitStatus.expired, .alreadyResolved] {
            let (form, _) = model()
            form.setText("re_abc", for: "key")
            _ = form.beginSubmit()
            form.finishSubmit(status)
            let expected: SecureFormPhase = status == .expired ? .expired : .resolvedElsewhere
            #expect(form.phase == expected)
            #expect(form.text(for: "key").isEmpty)
        }
    }

    @Test func cancellingClearsTheValuesAtOnce() {
        let (form, _) = model()
        form.setText("re_abc", for: "key")
        form.toggleReveal("key")
        #expect(form.beginCancel())
        #expect(form.phase == .cancelled)
        #expect(form.text(for: "key").isEmpty && !form.isRevealed("key"))
        #expect(!form.beginCancel())
    }

    @Test func aFailedCancelReopensTheFormEmpty() {
        let (form, _) = model()
        form.setText("re_abc", for: "key")
        #expect(form.beginCancel())
        form.finishCancel(.failed)
        #expect(form.phase.acceptsInput)
        #expect(form.text(for: "key").isEmpty)
    }

    @Test func aFormPastItsExpiryCannotBeSubmittedAndExpiresOnRefresh() {
        let (form, clock) = model()
        form.setText("re_abc", for: "key")
        #expect(form.canSubmit)
        clock.now = Date(timeIntervalSince1970: SecureFormFixture.expiry)
        #expect(form.isExpired && !form.canSubmit)
        #expect(form.beginSubmit() == nil)
        #expect(form.phase == .expired)
        #expect(form.text(for: "key").isEmpty)
    }

    @Test func refreshExpiresAnIdleFormAndWipesIt() {
        let (form, clock) = model()
        form.setText("re_abc", for: "key")
        clock.now = Date(timeIntervalSince1970: SecureFormFixture.expiry + 1)
        form.refresh()
        #expect(form.phase == .expired)
        #expect(form.text(for: "key").isEmpty)
    }

    @Test func aFormWithoutAnExpiryNeverExpiresLocally() {
        let (form, clock) = model(SecureFormFixture.request(expiresAt: nil))
        clock.advance(86_400)
        #expect(!form.isExpired)
    }

    @Test func goingToTheBackgroundWipesTypedValuesAndReveals() {
        let (form, _) = model(loginRequest)
        form.setText("ada@example.com", for: "email")
        form.setText(canary, for: "pw")
        form.toggleReveal("pw")
        form.enteredBackground()
        #expect(form.text(for: "email").isEmpty && form.text(for: "pw").isEmpty)
        #expect(!form.isRevealed("pw"))
        #expect(form.phase == .editing)
        #expect(!form.canSubmit)
    }

    @Test func aSettledEventClosesTheCardAndClearsValues() {
        let (form, _) = model()
        form.setText("re_abc", for: "key")
        form.apply(settled: .cancelled)
        #expect(form.phase == .cancelled)
        #expect(form.text(for: "key").isEmpty)
        form.apply(settled: .submitted)
        #expect(form.phase == .cancelled)
    }

    @Test func aTakeoverHasNoFieldsAndHandsBackWithEmptyValues() throws {
        let (form, _) = model(SecureFormFixture.request(kind: .takeover, fields: [], steps: ["Open it."]))
        #expect(form.canSubmit && !form.showsFields)
        let submission = try #require(form.beginSubmit())
        #expect(submission.values.isEmpty)
    }

    @Test func takeoverStagesFollowTheOpenAttempt() {
        let (form, clock) = model(SecureFormFixture.request(kind: .takeover, fields: []))
        #expect(form.takeoverStage == .waiting)
        form.beginTakeover()
        #expect(form.takeoverStage == .opening)
        form.takeoverOpened()
        guard case .inControl = form.takeoverStage else {
            Issue.record("expected inControl")
            return
        }
        clock.advance(102)
        #expect(form.takeoverElapsed == 102)
        let (failing, _) = model(SecureFormFixture.request(kind: .takeover, fields: []))
        failing.beginTakeover()
        failing.takeoverOpenFailed()
        #expect(failing.takeoverStage == .openFailed)
    }

    @Test func aConnectorWithoutFieldsSubmitsOnConnect() throws {
        let (form, _) = model(SecureFormFixture.request(kind: .connector, fields: [], serviceName: "Airtable"))
        #expect(form.showsOffer && !form.showsFields)
        let submission = try #require(form.connectTapped())
        #expect(submission.values.isEmpty)
        #expect(form.phase == .sending)
    }

    @Test func aConnectorWithFieldsShowsThemAfterConnectThenSubmits() throws {
        let request = SecureFormFixture.request(
            kind: .connector,
            fields: [SecureFormField(id: "pat", label: "Token", secret: true)],
            serviceName: "GitHub"
        )
        let (form, _) = model(request)
        #expect(form.showsOffer && !form.showsFields)
        #expect(form.connectTapped() == nil)
        #expect(!form.showsOffer && form.showsFields)
        #expect(!form.canSubmit)
        form.setText("github_pat_x", for: "pat")
        let submission = try #require(form.beginSubmit())
        #expect(submission.values["pat"]?.reveal() == "github_pat_x")
    }

    @Test func aFailedConnectorWithoutFieldsStaysOnTheOfferForARetry() throws {
        let (form, _) = model(SecureFormFixture.request(kind: .connector, fields: [], serviceName: "Airtable"))
        _ = form.connectTapped()
        form.finishSubmit(.failed)
        #expect(form.showsOffer)
        #expect(form.connectTapped() != nil)
    }
}
