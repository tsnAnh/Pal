import PalBotProfile
import PalDesign
import SwiftUI

struct ModelProviderRow: View {
    let provider: ModelProvider
    let face: ModelProviderFace
    let group: ModelProviderGroup
    let model: ModelProvidersModel

    @Environment(\.hermesTheme) private var theme
    @State private var editingAddress = false

    private var key: String { "modelProvider-\(provider.id)" }
    private var isWorking: Bool { model.isWorking(provider.id) }

    private var failure: String? {
        if case .failed(let text) = face.status { text } else { nil }
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            if let failure {
                Text(failure)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.destructive))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.leading, ProviderRowMetrics.textColumnInset)
                    .padding(.trailing, SettingsSurface.rowInset)
                    .padding(.bottom, SettingsSurface.rowVerticalPadding)
                    .accessibilityIdentifier("\(key)-status")
            }
            #if !os(macOS)
            if face.canRemove {
                ProviderDivider()
                ProviderTextButton(
                    title: "Remove", isDestructive: true, leadingInset: ProviderRowMetrics.textColumnInset, identifier: "\(key)-remove"
                ) { model.pendingRemoval = provider }
                .disabled(isWorking)
            }
            if face.canEditAddress { ProviderAddressRows(provider: provider, model: model, key: key) }
            #endif
        }
    }

    private var header: some View {
        HStack(spacing: ProviderRowMetrics.spacing) {
            ProviderLogo.tile(for: provider.id, name: provider.name)
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(provider.name)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(nameLines)
                if failure == nil, let detail = face.detail {
                    Text(detail)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .lineLimit(3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("\(key)-state")
            actions
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, SettingsSurface.rowVerticalPadding)
        .frame(minHeight: PalMetrics.rowMinimumHeight)
    }

    private var nameLines: Int {
        #if os(macOS)
        1
        #else
        2
        #endif
    }

    private var actions: some View {
        HStack(spacing: 6) {
            if let label = face.stateLabel {
                PalTag(label, tone: .bad)
                    .accessibilityIdentifier("\(key)-expired")
            }
            if isWorking { ProgressView().controlSize(.small) }
            #if os(macOS)
            if face.canEditAddress { addressButton }
            #endif
            if let title = face.primaryAction {
                Button(title) { Task { await model.signIn(provider) } }
                    .glassButtonStyle(prominent: isProminent)
                    .disabled(isWorking)
                    .accessibilityIdentifier("\(key)-action")
            }
            #if os(macOS)
            if face.canRemove {
                Button("Remove") { model.pendingRemoval = provider }
                    .glassButtonStyle()
                    .disabled(isWorking)
                    .accessibilityIdentifier("\(key)-remove")
            }
            #endif
        }
    }

    private var isProminent: Bool {
        #if os(macOS)
        group == .available
        #else
        false
        #endif
    }

    #if os(macOS)
    private var addressButton: some View {
        Button("Address") { editingAddress = true }
            .glassButtonStyle()
            .disabled(isWorking)
            .accessibilityIdentifier("\(key)-address")
            .popover(isPresented: $editingAddress, arrowEdge: .bottom) {
                MacProviderAddressEditor(provider: provider, model: model) { editingAddress = false }
            }
    }
    #endif
}
