import CoreGraphics
import Foundation
import SwiftUI
#if os(macOS)
import AppKit
#else
import UIKit
#endif

public enum PalMetrics {
    public static let screenMargin: CGFloat = 16
    public static let rowInset: CGFloat = 19
    public static let rowMinimumHeight: CGFloat = 48
    public static let rowVerticalPadding: CGFloat = 14
    public static let rowTextSpacing: CGFloat = 4
    public static let cardGap: CGFloat = 29
    public static let captionToCardGap: CGFloat = 8
    public static let separatorThickness: CGFloat = 1

    public static let smallRadius: CGFloat = 6
    public static let cardRadius: CGFloat = 12
    public static let tileRadius: CGFloat = 15
    public static let insetGroupRadius: CGFloat = 26
    public static let insetGroupMargin: CGFloat = 20
    public static let insetGroupRowHeight: CGFloat = 52

    public static let circleButtonDiameter: CGFloat = 44
    public static let circleButtonStrokeWidth: CGFloat = 0.7
    public static let sheetHeaderTopPadding: CGFloat = 20
    public static let sheetHeaderHorizontalPadding: CGFloat = 20
    public static let sheetHeaderBottomGap: CGFloat = 34
    public static let sheetCloseControlSize: CGFloat = 32
    public static let sheetGlassButtonSize: CGFloat = 33
    public static let stepperHeaderTopPadding: CGFloat = 16
    public static let stepperHeaderBottomGap: CGFloat = 12
    public static let sheetBottomInset: CGFloat = screenMargin
    public static let macPanelCloseTopInset: CGFloat = 8
    public static let macPanelCloseLeadingInset: CGFloat = 13
    public static let macPanelTitleClearance: CGFloat = sheetGlassButtonSize + 10

    public static let chipHeight: CGFloat = 34
    public static let chipCompactHeight: CGFloat = 28
    public static let chipHorizontalPadding: CGFloat = 13
    public static let chipSpacing: CGFloat = 8

    public static let pillHeight: CGFloat = 32
    public static let pillHorizontalPadding: CGFloat = 13
    public static let largePillHeight: CGFloat = 48
    public static let largePillHorizontalPadding: CGFloat = 40

    public static let floatingBarHeight: CGFloat = ChatMetrics.composerButtonDiameter + ChatMetrics.composerInset * 2
    public static let floatingBarMinimumMargin: CGFloat = ChatMetrics.edgeMargin
    public static let searchBarHeight: CGFloat = floatingBarHeight
    public static let searchBarHorizontalMargin: CGFloat = screenMargin
    public static let searchBarBottomPadding: CGFloat = -4
    public static let searchBarButtonGap: CGFloat = 8
    public static let searchBarPromptLine: CGFloat = 22
    public static let searchBarPromptPadding: CGFloat = 12

    public static let homeHeaderTopPadding: CGFloat = 0
    public static let heroDiameter: CGFloat = 88
    public static let heroAvatarFrame: CGFloat = 127
    public static let heroNameGap: CGFloat = 8
    public static let heroCellWidth: CGFloat = 96
    public static let heroAccessibilityCellWidth: CGFloat = 260
    public static let heroSpacing: CGFloat = 20
    public static let heroRowSpacing: CGFloat = 16
    public static let heroTopPadding: CGFloat = 10
    public static let homeRowPitch: CGFloat = 64
    public static let denseHomeRowPitch: CGFloat = 56
    public static let denseHomeRowAvatarSlot: CGFloat = 36
    public static let denseHomeRowAvatarFrame: CGFloat = 43
    public static let homeRowAvatarFrame: CGFloat = 48
    public static let homeRowAvatarSlot: CGFloat = 40
    public static let homeRowInset: CGFloat = screenMargin
    public static let homeRowGap: CGFloat = 12
    public static let homeRowVerticalPadding: CGFloat = 12
    public static let homeRowTextGap: CGFloat = 2
    public static let homeRowDividerInset: CGFloat = homeRowInset + homeRowAvatarSlot + homeRowGap
    public static let unreadDotDiameter: CGFloat = 8
    public static let homeEmptyTopGap: CGFloat = 24
    public static let homeEmptyHorizontalPadding: CGFloat = 32
    public static let homeEmptyPillHeight: CGFloat = 44
    public static let homeEmptyPillHorizontalPadding: CGFloat = 20

    public static let pickerCell: CGFloat = 60
    public static let pickerShapeFrame: CGFloat = 51
    public static let swatchDiameter: CGFloat = 26
    public static let swatchSelectedDiameter: CGFloat = 36
    public static let swatchRowPitch: CGFloat = 43.5
    public static let swatchPitch: CGFloat = 60
    public static let createPreviewFrame: CGFloat = 201
    public static let createButtonHeight: CGFloat = 56
    public static let createPreviewBox: CGFloat = 138
    public static let nameFieldHeight: CGFloat = 53
    public static let nameFieldHorizontalMargin: CGFloat = 16

    public static let primaryBadgeDiameterRatio: CGFloat = 0.25
    public static let primaryBadgeRingRatio: CGFloat = 0.028
    public static let primaryBadgeCenterOffsetRatio: CGFloat = 0.386
}

public enum PalTextStyle: CaseIterable, Sendable {
    case rowTitle
    case rowSubtitle
    case rowValue
    case sectionCaption
    case footnoteCaption
    case sheetTitle
    case botName
    case botPreview
    case timestamp
    case heroName
    case chip
    case pill
    case largePill
    case searchPrompt
    case version
    case nameField
    case chatBody
    case chatStatus
    case unreadLabel
    case composerField
    case chatCode
    case documentBody

    public var textStyle: Font.TextStyle {
        #if os(macOS)
        macTextStyle
        #else
        iosTextStyle
        #endif
    }

    private var iosTextStyle: Font.TextStyle {
        switch self {
        case .rowTitle, .rowValue, .searchPrompt, .largePill, .chatBody, .composerField, .documentBody: .body
        case .sheetTitle, .botName: .headline
        case .rowSubtitle, .sectionCaption, .footnoteCaption, .timestamp, .heroName, .pill, .version, .chatCode: .footnote
        case .botPreview, .chip, .chatStatus: .subheadline
        case .unreadLabel: .caption
        case .nameField: .title3
        }
    }

    private var macTextStyle: Font.TextStyle {
        switch self {
        case .rowTitle, .rowValue, .searchPrompt, .largePill, .chatBody, .composerField, .botName, .botPreview, .chip,
             .pill, .chatStatus:
            .body
        case .sheetTitle, .nameField, .documentBody: .title3
        case .rowSubtitle, .sectionCaption, .footnoteCaption: .subheadline
        case .timestamp, .heroName, .version, .unreadLabel: .caption
        case .chatCode: .callout
        }
    }

    public var size: CGFloat { PalTypeRamp.size(of: textStyle) }

    public var weight: Font.Weight? {
        switch self {
        case .largePill, .sheetTitle: .semibold
        case .nameField: .medium
        default: nil
        }
    }

    public var font: Font { .ramp(iOS: iosTextStyle, mac: macTextStyle, weight: weight) }
}

extension Font {
    public static func ramp(
        iOS: Font.TextStyle, mac: Font.TextStyle, weight: Font.Weight? = nil, design: Font.Design? = nil
    ) -> Font {
        #if os(macOS)
        .system(mac, design: design, weight: weight)
        #else
        .system(iOS, design: design, weight: weight)
        #endif
    }
}

public enum PalTypeRamp {
    public static func size(of style: Font.TextStyle) -> CGFloat {
        #if os(macOS)
        NSFont.preferredFont(forTextStyle: platformStyle(style)).pointSize
        #else
        UIFont.preferredFont(
            forTextStyle: platformStyle(style),
            compatibleWith: UITraitCollection(preferredContentSizeCategory: .large)
        ).pointSize
        #endif
    }

    #if os(macOS)
    private static func platformStyle(_ style: Font.TextStyle) -> NSFont.TextStyle {
        platformStyles[style] ?? .body
    }

    private static let platformStyles: [Font.TextStyle: NSFont.TextStyle] = [
        .largeTitle: .largeTitle, .title: .title1, .title2: .title2, .title3: .title3, .headline: .headline,
        .subheadline: .subheadline, .body: .body, .callout: .callout, .footnote: .footnote, .caption: .caption1,
        .caption2: .caption2,
    ]
    #else
    private static func platformStyle(_ style: Font.TextStyle) -> UIFont.TextStyle {
        platformStyles[style] ?? .body
    }

    private static let platformStyles: [Font.TextStyle: UIFont.TextStyle] = [
        .largeTitle: .largeTitle, .title: .title1, .title2: .title2, .title3: .title3, .headline: .headline,
        .subheadline: .subheadline, .body: .body, .callout: .callout, .footnote: .footnote, .caption: .caption1,
        .caption2: .caption2,
    ]
    #endif
}

struct PalTextModifier: ViewModifier {
    let style: PalTextStyle

    func body(content: Content) -> some View {
        content.font(style.font)
    }
}

public struct ChatLineBox: Equatable, Sendable {
    public let height: CGFloat
    public let baselineOffset: CGFloat
    public let leading: CGFloat
    public let capHeight: CGFloat

    public var textBaselineShift: CGFloat {
        #if os(macOS)
        if #available(macOS 26, *) { return -baselineOffset }
        return 0
        #else
        return -baselineOffset
        #endif
    }

    public init(fontSize: CGFloat) {
        #if os(macOS)
        let font = NSFont.systemFont(ofSize: fontSize)
        #else
        let font = UIFont.systemFont(ofSize: fontSize)
        #endif
        height = (fontSize * ChatMetrics.bodyLineHeight / PalTextStyle.chatBody.size).rounded()
        baselineOffset = (height - font.ascender + font.descender) / 2
        leading = max(0, height - (font.ascender - font.descender + font.leading).rounded(.up))
        capHeight = font.capHeight
    }
}

struct ChatTextModifier: ViewModifier {
    let style: PalTextStyle
    @ScaledMetric private var size: CGFloat

    init(style: PalTextStyle) {
        self.style = style
        _size = ScaledMetric(wrappedValue: style.size, relativeTo: style.textStyle)
    }

    func body(content: Content) -> some View {
        let line = ChatLineBox(fontSize: size)
        let text = content.font(style.font)
        #if os(macOS)
        if #available(macOS 26, *) {
            text
                .lineHeight(.exact(points: line.height))
                .baselineOffset(-line.baselineOffset)
        } else {
            text
                .lineSpacing(line.leading)
                .padding(.vertical, line.leading / 2)
        }
        #else
        text
            .lineHeight(.exact(points: line.height))
            .baselineOffset(-line.baselineOffset)
        #endif
    }
}

extension View {
    public func hermesText(_ style: PalTextStyle) -> some View {
        modifier(PalTextModifier(style: style))
    }

    public func chatText(_ style: PalTextStyle) -> some View {
        modifier(ChatTextModifier(style: style))
    }

    public func chatRowFrame(for sender: ChatSender) -> some View {
        frame(maxWidth: .infinity, alignment: ChatMetrics.rowAlignment(for: sender))
    }
}

public enum ChatSender: Sendable {
    case bot
    case user
    case system
}

public enum ChatMetrics {
    public static func rowAlignment(for sender: ChatSender) -> Alignment {
        switch sender {
        case .bot: .leading
        case .user: .trailing
        case .system: .center
        }
    }
    public static func bubbleColumnAlignment(_ side: HorizontalAlignment) -> Alignment {
        rowAlignment(for: side == .trailing ? .user : .bot)
    }
    #if os(macOS)
    public static let edgeMargin: CGFloat = 24
    #else
    public static let edgeMargin: CGFloat = 16
    #endif
    public static let bubbleHorizontalPadding: CGFloat = 12
    public static let bubbleVerticalPadding: CGFloat = 8
    public static let bubbleRadius: CGFloat = 18
    #if os(macOS)
    public static let readingColumn: CGFloat = 680
    public static let bubbleMaxWidth: CGFloat = 530
    #else
    public static let bubbleWidthFraction: CGFloat = 0.78
    public static let padColumn: CGFloat = 720
    #endif
    public static func bubbleWidth(inColumn column: CGFloat) -> CGFloat {
        #if os(macOS)
        min(column, bubbleMaxWidth)
        #else
        column * bubbleWidthFraction
        #endif
    }
    public static let sameSenderGap: CGFloat = 12
    public static let senderSwitchGap: CGFloat = 24
    public static let bubbleTrailingGap: CGFloat = 60
    public static let rowSpacing: CGFloat = 12
    #if os(macOS)
    public static let bodyLineHeight: CGFloat = 20
    public static let composerClearance: CGFloat = 24
    #else
    public static let bodyLineHeight: CGFloat = 23
    public static let composerClearance: CGFloat = 16
    #endif
    public static let blockSpacing: CGFloat = 12
    public static let listItemSpacing: CGFloat = 4
    public static func spacing(betweenListItems: Bool) -> CGFloat {
        betweenListItems ? listItemSpacing : blockSpacing
    }
    public static let separatorTopPadding: CGFloat = 24
    public static let separatorBottomPadding: CGFloat = 16
    public static let runHeaderGap: CGFloat = 8
    public static let runHeaderBottomGap: CGFloat = 4
    #if os(macOS)
    public static let runAvatarSize: CGFloat = 20
    #else
    public static let runAvatarSize: CGFloat = 24
    #endif
    public static let runAvatarMaxSize: CGFloat = runAvatarSize * 2
    public static let unreadTopPadding: CGFloat = 24
    public static let unreadBottomPadding: CGFloat = 8
    public static let unreadLabelGap: CGFloat = 12
    public static let unreadLineThickness: CGFloat = 1
    public static let statusLeadingInset: CGFloat = 24
    public static let statusTextGap: CGFloat = 8
    #if os(macOS)
    public static let composerHeight: CGFloat = 44
    #else
    public static let composerHeight: CGFloat = 48
    #endif
    public static let composerButtonDiameter: CGFloat = 34
    public static let composerInset: CGFloat = 7
    public static let headerButtonDiameter: CGFloat = 44
    public static let headerAvatarSize: CGFloat = 26
    public static let scrollButtonDiameter: CGFloat = 36
    public static let workingAvatarSize: CGFloat = 20
    public static let workingMoodPeriod: Double = 1.6
    public static let minimumHitTarget: CGFloat = {
        #if os(macOS)
        40
        #else
        44
        #endif
    }()
    public static let linkAvatarSize: CGFloat = 20
    public static let threadHeaderAvatarSize: CGFloat = 30
    public static let threadAvatarSize: CGFloat = 18
    public static let threadAvatarGap: CGFloat = 8
    public static let threadNameInset: CGFloat = 10
    public static let threadPillHeight: CGFloat = 36
}
