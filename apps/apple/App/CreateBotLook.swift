import PalDesign
import SwiftUI

struct BotLookMetrics {
    let shapeCell: CGFloat
    let shapeAvatar: CGFloat
    let swatch: CGFloat
    let swatchCell: CGFloat

    static let phone = BotLookMetrics(shapeCell: 56, shapeAvatar: 40, swatch: 32, swatchCell: 48)
    static let mac = BotLookMetrics(shapeCell: 44, shapeAvatar: 32, swatch: 24, swatchCell: 32)

    var swatchRing: CGFloat { swatch + 8 }
}

struct BotLookGridLayout: Layout {
    let columns: Int
    var centersLastRow = false

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let cell = cellSize(proposal: proposal, subviews: subviews)
        let rows = (subviews.count + columns - 1) / columns
        return CGSize(width: cell.width * CGFloat(columns), height: cell.height * CGFloat(rows))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let cell = CGSize(width: bounds.width / CGFloat(columns), height: cellSize(proposal: proposal, subviews: subviews).height)
        for (index, subview) in subviews.enumerated() {
            let row = index / columns
            let rowCount = min(columns, subviews.count - row * columns)
            let inset = centersLastRow ? CGFloat(columns - rowCount) * cell.width / 2 : 0
            let origin = CGPoint(
                x: bounds.minX + inset + CGFloat(index % columns) * cell.width,
                y: bounds.minY + CGFloat(row) * cell.height
            )
            subview.place(at: CGPoint(x: origin.x + cell.width / 2, y: origin.y + cell.height / 2), anchor: .center, proposal: ProposedViewSize(cell))
        }
    }

    private func cellSize(proposal: ProposedViewSize, subviews: Subviews) -> CGSize {
        let ideal = subviews.map { $0.sizeThatFits(.unspecified) }
        let height = ideal.map(\.height).max() ?? 0
        let natural = ideal.map(\.width).max() ?? 0
        return CGSize(width: proposal.width.map { $0 / CGFloat(columns) } ?? natural, height: height)
    }
}

struct CreateBotShapeGrid: View {
    @Bindable var model: CreateBotModel
    let metrics: BotLookMetrics
    var showsKeyboardFocus = false

    var body: some View {
        BotLookGridLayout(columns: 5, centersLastRow: true) {
            ForEach(BotLookCatalog.shapes, id: \.self) { kind in cell(kind) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text("Shape"))
        .accessibilityIdentifier("botLookPicker")
    }

    private func cell(_ kind: BlobKind) -> some View {
        let selected = kind == model.shape
        let frame = RoundedRectangle(cornerRadius: 12, style: .continuous)
        let spec = BotAvatarSpec(
            name: model.seed,
            meta: BotAvatarMeta(shape: BotLookCatalog.shapeString(seed: model.seed, kind: kind), color: model.colorHex, custom: true)
        )
        return Button { model.shape = kind } label: {
            BotAvatarView(spec: spec, size: metrics.shapeAvatar, animated: false)
                .frame(width: metrics.shapeCell, height: metrics.shapeCell)
                .overlay {
                    if selected { frame.strokeBorder(PalTokens.textPrimary, lineWidth: 2) }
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
    let columns: Int
    var showsKeyboardFocus = false

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        BotLookGridLayout(columns: columns) {
            ForEach(BotLookCatalog.swatches) { option in cell(option) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text("Colour"))
        .accessibilityIdentifier("botColourPicker")
    }

    private func cell(_ option: BotLookCatalog.Swatch) -> some View {
        let selected = option.hex.caseInsensitiveCompare(model.colorHex) == .orderedSame
        let color = AvatarColor(css: option.hex)
        return Button { model.colorHex = option.hex } label: {
            ZStack {
                Circle().fill(color?.swiftUIColor ?? .gray).frame(width: metrics.swatch, height: metrics.swatch)
                    .overlay {
                        if color?.isWhite == true {
                            Circle().strokeBorder(Color(theme.palette.separator), lineWidth: PalMetrics.separatorThickness)
                        }
                    }
                if selected {
                    Circle().strokeBorder(PalTokens.textPrimary, lineWidth: 2).frame(width: metrics.swatchRing, height: metrics.swatchRing)
                }
                if selected, showsKeyboardFocus {
                    Circle().strokeBorder(PalTokens.link, lineWidth: 2).frame(width: metrics.swatchRing + 6, height: metrics.swatchRing + 6)
                }
            }
            .frame(width: metrics.swatchCell, height: metrics.swatchCell)
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(BotLookCatalog.swatchAccessibilityLabel(option, isSelected: false)))
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier("botSwatch-\(option.hex.dropFirst())")
    }
}

struct BotLookCaption: View {
    let title: LocalizedStringKey
    let style: BotFormStyle
    var alignment: Alignment = .leading

    var body: some View {
        Text(title)
            .font(style.captionFont.weight(.medium))
            .foregroundStyle(PalTokens.textSecondary)
            .frame(maxWidth: .infinity, alignment: alignment)
            .accessibilityHidden(true)
    }
}
