import PalDesign
import SwiftUI

struct BotLookMetrics {
    let shapeCell: CGFloat
    let shapeAvatar: CGFloat
    let shapeColumns: Int
    let swatch: CGFloat
    let swatchColumns: Int
    let swatchPitch: CGFloat
    let previewTile: CGFloat
    let previewAvatar: CGFloat
    let previewRadius: CGFloat
    let fieldHeight: CGFloat
    let cardRadius: CGFloat
    let rowHeight: CGFloat
    let rowInset: CGFloat
    let style: BotFormStyle
    let usesControlCardInLight: Bool

    static let phone = BotLookMetrics(
        shapeCell: 40, shapeAvatar: 32, shapeColumns: 7, swatch: 30, swatchColumns: 6, swatchPitch: 44,
        previewTile: 78, previewAvatar: 62, previewRadius: 22, fieldHeight: 50, cardRadius: 16, rowHeight: 48, rowInset: 14,
        style: .sheet, usesControlCardInLight: false
    )
    static let mac = BotLookMetrics(
        shapeCell: 46, shapeAvatar: 34, shapeColumns: 9, swatch: 28, swatchColumns: BotLookCatalog.swatches.count, swatchPitch: 28,
        previewTile: 72, previewAvatar: 58, previewRadius: 20, fieldHeight: 44, cardRadius: 12, rowHeight: 40, rowInset: 12,
        style: .panel, usesControlCardInLight: true
    )

    static let shapePitchGap: CGFloat = 6
    var shapePitch: CGFloat { shapeCell + Self.shapePitchGap }

    var shapeRowLengths: [Int] { Self.rowLengths(count: BotLookCatalog.shapes.count, columns: shapeColumns) }
    var swatchRowLengths: [Int] { Self.rowLengths(count: BotLookCatalog.swatches.count, columns: swatchColumns) }

    private static func rowLengths(count: Int, columns: Int) -> [Int] {
        stride(from: 0, to: count, by: columns).map { min(columns, count - $0) }
    }
}

struct BotLookGridLayout: Layout {
    let columns: Int
    let cell: CGSize
    let pitch: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let rows = (subviews.count + columns - 1) / columns
        let height = CGFloat(max(rows, 1) - 1) * pitch + cell.height
        return CGSize(width: proposal.width ?? cell.width * CGFloat(columns), height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let span = columns > 1 ? (bounds.width - cell.width) / CGFloat(columns - 1) : 0
        for (index, subview) in subviews.enumerated() {
            let center = CGPoint(
                x: bounds.minX + cell.width / 2 + CGFloat(index % columns) * span,
                y: bounds.minY + cell.height / 2 + CGFloat(index / columns) * pitch
            )
            subview.place(at: center, anchor: .center, proposal: ProposedViewSize(cell))
        }
    }
}

extension BotLookMetrics {
    func ring(for hex: String) -> Color {
        guard let color = AvatarColor(css: hex), !color.isWhite else { return PalTokens.textPrimary }
        return color.swiftUIColor
    }
}

private struct BotLookCardBackground: ViewModifier {
    let metrics: BotLookMetrics

    @Environment(\.colorScheme) private var colorScheme

    func body(content: Content) -> some View {
        let fill = metrics.usesControlCardInLight && colorScheme == .light ? PalTokens.control : PalTokens.elevated
        content.background(fill, in: RoundedRectangle(cornerRadius: metrics.cardRadius, style: .continuous))
    }
}

extension View {
    func botLookCard(_ metrics: BotLookMetrics) -> some View { modifier(BotLookCardBackground(metrics: metrics)) }
}

struct BotLookCard<Content: View>: View {
    let title: LocalizedStringKey
    let metrics: BotLookMetrics
    var bottomPadding: CGFloat = 10
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(metrics.style.captionFont.weight(.medium))
                .foregroundStyle(PalTokens.textTertiary)
                .padding(.leading, 2)
                .accessibilityHidden(true)
            content
        }
        .padding(.horizontal, 12)
        .padding(.top, 12)
        .padding(.bottom, bottomPadding)
        .frame(maxWidth: .infinity, alignment: .leading)
        .botLookCard(metrics)
    }
}

struct CreateBotShapeGrid: View {
    @Bindable var model: CreateBotModel
    let metrics: BotLookMetrics
    var showsKeyboardFocus = false

    var body: some View {
        BotLookGridLayout(
            columns: metrics.shapeColumns, cell: CGSize(width: metrics.shapeCell, height: metrics.shapeCell), pitch: metrics.shapePitch
        ) {
            ForEach(BotLookCatalog.shapes, id: \.self) { kind in cell(kind) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text("Shape"))
        .accessibilityIdentifier("botLookPicker")
    }

    private func cell(_ kind: BlobKind) -> some View {
        let selected = kind == model.shape
        let frame = RoundedRectangle(cornerRadius: 13, style: .continuous)
        let ring = metrics.ring(for: model.colorHex)
        let spec = BotAvatarSpec(
            name: model.seed,
            meta: BotAvatarMeta(shape: BotLookCatalog.shapeString(seed: model.seed, kind: kind), color: model.colorHex, custom: true)
        )
        return Button { model.shape = kind } label: {
            BotAvatarView(spec: spec, size: metrics.shapeAvatar, animated: false)
                .frame(width: metrics.shapeCell, height: metrics.shapeCell)
                .background {
                    if selected { frame.fill(ring.opacity(0.12)) }
                }
                .overlay {
                    if selected { frame.strokeBorder(ring, lineWidth: 2) }
                }
                .overlay {
                    if selected, showsKeyboardFocus { frame.inset(by: -3).strokeBorder(PalTokens.link, lineWidth: 2) }
                }
                .contentShape(frame)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(BotLookCatalog.shapeAccessibilityLabel(kind, isSelected: false)))
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier("botShape-\(kind.rawValue)")
    }
}

struct CreateBotSwatchGrid: View {
    @Bindable var model: CreateBotModel
    let metrics: BotLookMetrics
    var showsKeyboardFocus = false

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        BotLookGridLayout(
            columns: metrics.swatchColumns, cell: CGSize(width: metrics.swatch, height: metrics.swatch), pitch: metrics.swatchPitch
        ) {
            ForEach(BotLookCatalog.swatches) { option in cell(option) }
        }
        .padding(.horizontal, 4)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text("Colour"))
        .accessibilityIdentifier("botColourPicker")
    }

    private func cell(_ option: BotLookCatalog.Swatch) -> some View {
        let selected = option.hex.caseInsensitiveCompare(model.colorHex) == .orderedSame
        let color = AvatarColor(css: option.hex)
        let ring = metrics.ring(for: option.hex)
        return Button { model.colorHex = option.hex } label: {
            ZStack {
                Circle().fill(color?.swiftUIColor ?? .gray)
                    .overlay {
                        if color?.isWhite == true {
                            Circle().strokeBorder(Color(theme.palette.separator), lineWidth: PalMetrics.separatorThickness)
                        }
                    }
                if selected {
                    Circle().strokeBorder(ring, lineWidth: 2).frame(width: metrics.swatch + 10, height: metrics.swatch + 10)
                }
                if selected, showsKeyboardFocus {
                    Circle().strokeBorder(PalTokens.link, lineWidth: 2).frame(width: metrics.swatch + 16, height: metrics.swatch + 16)
                }
            }
            .frame(width: metrics.swatch, height: metrics.swatch)
            .contentShape(Circle().inset(by: -6))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(BotLookCatalog.swatchAccessibilityLabel(option, isSelected: false)))
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier("botSwatch-\(option.hex.dropFirst())")
    }
}
