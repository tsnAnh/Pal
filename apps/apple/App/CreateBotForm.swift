import PalDesign
import SwiftUI

struct CreateBotHead: View {
    @Bindable var model: CreateBotModel
    @Binding var isFocused: Bool
    let metrics: BotLookMetrics
    let onSubmit: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            CreateBotPreviewTile(spec: model.spec, hex: model.colorHex, metrics: metrics)
            BotNameField(
                text: $model.name, isFocused: $isFocused, state: model.nameState, failure: model.failure?.message,
                style: metrics.style, alignment: .leading, handle: handle, createLook: metrics, onSubmit: onSubmit
            )
        }
    }

    private var handle: LocalizedStringKey {
        let slug = model.identity.slug
        return slug.isEmpty ? "Handle appears as you type" : "Handle @\(slug)"
    }
}

struct CreateBotShapeCard: View {
    @Bindable var model: CreateBotModel
    let metrics: BotLookMetrics
    var showsKeyboardFocus = false

    var body: some View {
        BotLookCard(title: "Shape", metrics: metrics) {
            CreateBotShapeGrid(model: model, metrics: metrics, showsKeyboardFocus: showsKeyboardFocus)
        }
    }
}

struct CreateBotColorCard: View {
    @Bindable var model: CreateBotModel
    let metrics: BotLookMetrics
    var showsKeyboardFocus = false

    var body: some View {
        BotLookCard(title: "Color", metrics: metrics, bottomPadding: metrics.style == .sheet ? 16 : 14) {
            CreateBotSwatchGrid(model: model, metrics: metrics, showsKeyboardFocus: showsKeyboardFocus)
        }
    }
}
