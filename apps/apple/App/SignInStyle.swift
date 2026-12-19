import PalDesign
import SwiftUI

enum SignInMetrics {
    #if os(macOS)
    static let blobDiameter: CGFloat = 72
    static let columnWidth: CGFloat = 320
    static let topPadding: CGFloat = 64
    static let fieldHeight: CGFloat = 28
    static let fieldRadius: CGFloat = 8
    static let buttonHeight: CGFloat = 32
    #else
    static let blobDiameter: CGFloat = 96
    static let columnWidth: CGFloat = 480
    static let topPadding: CGFloat = 56
    static let buttonHeight: CGFloat = 50
    #endif
    static let pageMargin: CGFloat = 20
    static let headingSpacing: CGFloat = 8
    static let headingBottom: CGFloat = 24
    static let labelWidth: CGFloat = 104
    static let rowSpacing: CGFloat = 12
    static let fieldSpacing: CGFloat = 12
    static let labelToField: CGFloat = 6
    static let messageTop: CGFloat = 8
    static let buttonTop: CGFloat = 24
    static let footnoteTop: CGFloat = 16
    static let linkTop: CGFloat = 16
    static let busyOpacity: Double = 0.6
    static let buttonGlyphSize: CGFloat = 24
    static let buttonGlyphInset: CGFloat = 14
    static let blobBodyFill: CGFloat = 0.76
}

struct CapsuleButtonLabel<Leading: View>: View {
    let title: String
    let leading: Leading
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        Text(title)
            .font(.ramp(iOS: .body, mac: .body, weight: .semibold))
            .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
            .multilineTextAlignment(.center)
            .padding(.vertical, dynamicTypeSize.isAccessibilitySize ? SignInMetrics.messageTop : 0)
            .padding(.horizontal, SignInMetrics.buttonGlyphInset * 2 + SignInMetrics.buttonGlyphSize)
            .frame(maxWidth: .infinity, minHeight: SignInMetrics.buttonHeight)
            .overlay(alignment: .leading) {
                leading
                    .frame(width: SignInMetrics.buttonGlyphSize, height: SignInMetrics.buttonGlyphSize)
                    .padding(.leading, SignInMetrics.buttonGlyphInset)
            }
    }
}

struct PrimaryCapsuleButton: View {
    let title: String
    let isBusy: Bool
    var fillsWidth = true
    let action: () -> Void

    @Environment(\.isEnabled) private var isEnabled

    private var muted: Bool { !isEnabled && !isBusy }
    private var ink: Color { muted ? PalTokens.textTertiary : PalTokens.inverseText }
    private var fill: Color { muted ? PalTokens.control : PalTokens.inverseFill }

    var body: some View {
        Button(action: action) {
            label
                .foregroundStyle(ink)
                .background(fill, in: shape)
                .contentShape(shape)
        }
        .buttonStyle(.plain)
    }

    private var shape: some Shape {
        #if os(macOS)
        RoundedRectangle(cornerRadius: SignInMetrics.fieldRadius, style: .continuous)
        #else
        Capsule()
        #endif
    }

    @ViewBuilder
    private var label: some View {
        if fillsWidth {
            CapsuleButtonLabel(title: title, leading: spinner)
        } else {
            HStack(spacing: 6) {
                spinner
                Text(title)
            }
            .padding(.horizontal, 12)
            .frame(minHeight: 28)
        }
    }

    @ViewBuilder
    private var spinner: some View {
        if isBusy {
            ProgressView().controlSize(.small).tint(ink)
        }
    }
}

struct SignInHeading: View {
    private static let palSpec = BotAvatarSpec(name: BotAvatarSpec.primaryName, meta: BotAvatarMeta())

    var body: some View {
        VStack(spacing: SignInMetrics.headingSpacing) {
            BotAvatarView(spec: Self.palSpec, size: SignInMetrics.blobDiameter / SignInMetrics.blobBodyFill)
                .frame(width: SignInMetrics.blobDiameter, height: SignInMetrics.blobDiameter)
                .accessibilityHidden(true)
            Text(verbatim: "Pal")
                .font(.ramp(iOS: .largeTitle, mac: .title, weight: .bold))
                .foregroundStyle(PalTokens.textPrimary)
                .padding(.top, 4)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("signInTitle")
            Text("Your team of always-on Pals that finish the work")
                .font(.body)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity)
        .padding(.bottom, SignInMetrics.headingBottom)
    }
}
