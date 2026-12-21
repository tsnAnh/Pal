import CoreGraphics
import Foundation
import PalProtocol
import PalSettings
import Testing

@testable import Pal

@MainActor
@Suite("Owner intro model")
struct OwnerIntroModelTests {
    private struct Offline: Error {}

    private final class Outcome {
        var finished: [Bool] = []
    }

    private nonisolated static func aboutYou(name: String) -> JSONValue {
        .object(["name": .string(name), "timezone": .string(""), "timezone_auto": .bool(false), "photo_version": .string("")])
    }

    private static func model(
        suggested: String = "",
        outcome: Outcome = Outcome(),
        reply: @escaping @Sendable (String) throws -> JSONValue = { _ in aboutYou(name: "Taylor") }
    ) -> OwnerIntroModel {
        let root = FileManager.default.temporaryDirectory.appending(path: "owner-intro-\(UUID().uuidString)", directoryHint: .isDirectory)
        let owner = OwnerProfile(
            cache: CacheStore(root: root),
            account: { "test|me" },
            api: { SettingsAPI(call: { method, _ in try reply(method) }) }
        )
        return OwnerIntroModel(owner: owner, suggestedName: suggested) { outcome.finished.append($0) }
    }

    private static func pixel() -> CGImage {
        let context = CGContext(
            data: nil, width: 4, height: 4, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        )!
        return context.makeImage()!
    }

    @Test("a long name is cut to the limit")
    func nameIsTruncated() {
        let model = Self.model()
        model.name = String(repeating: "a", count: 200)
        #expect(model.name.count == OwnerIntroModel.nameLimit)
    }

    @Test("a blank name cannot continue")
    func blankNameCannotContinue() {
        let model = Self.model()
        model.name = "   "
        #expect(!model.canContinue)
        model.name = " Taylor "
        #expect(model.canContinue)
        #expect(model.trimmedName == "Taylor")
    }

    @Test("the suggested name is the first word of the full name")
    func suggestedNameIsFirstWord() {
        #expect(OwnerIntroModel.suggestedName(fullName: "Taylor Nguyen") == "Taylor")
        #expect(OwnerIntroModel.suggestedName(fullName: "  ") == "")
        #expect(Self.model(suggested: "Taylor").name == "Taylor")
    }

    @Test("an unreadable picture reports a problem and stays on the form")
    func unreadablePictureStaysOnForm() {
        let model = Self.model()
        model.photoPicked(nil)
        #expect(model.photoProblem == OwnerPhotoCopy.unusable)
        guard case .form = model.step else {
            Issue.record("expected the form step")
            return
        }
    }

    @Test("a picked picture opens the crop step and clears an earlier problem")
    func pickedPictureOpensCrop() {
        let model = Self.model()
        model.photoPicked(nil)
        model.photoPicked(Self.pixel())
        #expect(model.photoProblem == nil)
        guard case .crop = model.step else {
            Issue.record("expected the crop step")
            return
        }
        #expect(model.blocksSwipeDismissal)
    }

    @Test("escape in the crop step returns to the form without finishing")
    func escapeInCropReturnsToForm() {
        let outcome = Outcome()
        let model = Self.model(outcome: outcome)
        model.photoPicked(Self.pixel())
        model.escape()
        guard case .form = model.step else {
            Issue.record("expected the form step")
            return
        }
        #expect(outcome.finished.isEmpty)
        #expect(!model.blocksSwipeDismissal)
    }

    @Test("escape on the form finishes without saving")
    func escapeOnFormFinishesUnsaved() {
        let outcome = Outcome()
        let model = Self.model(outcome: outcome)
        model.escape()
        #expect(outcome.finished == [false])
    }

    @Test("a failed save reports a problem, finishes nothing and can be retried")
    func failedSaveCanBeRetried() async {
        let outcome = Outcome()
        let model = Self.model(outcome: outcome, reply: { _ in throw Offline() })
        model.name = "Taylor"
        await model.save()
        #expect(model.saveProblem == OwnerPhotoCopy.saveFailed)
        #expect(outcome.finished.isEmpty)
        #expect(!model.isSaving)
        #expect(model.canContinue)
    }

    @Test("a blank name never reaches the gateway")
    func blankNameDoesNotSave() async {
        let outcome = Outcome()
        let model = Self.model(outcome: outcome, reply: { _ in throw Offline() })
        await model.save()
        #expect(model.saveProblem == nil)
        #expect(outcome.finished.isEmpty)
    }

    @Test("a saved name shows the greeting, then finishes as saved")
    func savedNameGreetsThenFinishes() async {
        let outcome = Outcome()
        let model = Self.model(outcome: outcome)
        model.name = "Taylor"
        await model.save()
        #expect(outcome.finished == [true])
        guard case .saved = model.step else {
            Issue.record("expected the saved step")
            return
        }
        #expect(model.blocksSwipeDismissal)
    }
}
