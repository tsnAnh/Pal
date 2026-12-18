import CoreGraphics
@testable import PalDesign
import SwiftUI
import Testing

@Suite("Every text role sits on the approved type ramp")
struct PalTypeRampTests {
    #if os(macOS)
    private let approvedSizes: Set<CGFloat> = [15, 13, 12, 11, 10]
    #else
    private let approvedSizes: Set<CGFloat> = [34, 22, 20, 17, 16, 15, 13, 12]
    #endif

    @Test("each role renders at a size on its platform's ramp", arguments: PalTextStyle.allCases)
    func roleSizeIsOnTheRamp(style: PalTextStyle) {
        #expect(approvedSizes.contains(style.size), "\(style) is \(style.size)pt")
    }

    @Test("chat body follows the approved line height")
    func chatBodyLineHeight() {
        #if os(macOS)
        #expect(PalTextStyle.chatBody.size == 13)
        #expect(ChatLineBox(fontSize: PalTextStyle.chatBody.size).height == 20)
        #else
        #expect(PalTextStyle.chatBody.size == 17)
        #expect(ChatLineBox(fontSize: PalTextStyle.chatBody.size).height == 23)
        #endif
    }
}
