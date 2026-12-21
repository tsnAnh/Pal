#if os(macOS)
import PalDesign
import SwiftUI

struct MacModalScrim: View {
    var surface = MacMotion.Surface.panel
    let dismiss: () -> Void

    var body: some View {
        PalTokens.scrim
            .contentShape(Rectangle())
            .onTapGesture(perform: dismiss)
            .accessibilityHidden(true)
            .macTransition(surface, scrim: true)
    }
}

struct MacPanelCloseOverride: Equatable {
    var identifier: String?
    var hidden = false
}

struct MacPanelCloseKey: PreferenceKey {
    static let defaultValue = MacPanelCloseOverride()

    static func reduce(value: inout MacPanelCloseOverride, nextValue: () -> MacPanelCloseOverride) {
        let next = nextValue()
        value = MacPanelCloseOverride(identifier: next.identifier ?? value.identifier, hidden: next.hidden || value.hidden)
    }
}

struct MacModalHugging: Layout {
    let frame: MacModalFrame

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let ideal = subviews.first?.sizeThatFits(ProposedViewSize(width: frame.width, height: nil)).height ?? 0
        return CGSize(width: frame.width, height: min(ideal, frame.maxHeight))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, proposal: ProposedViewSize(bounds.size))
    }
}

extension View {
    @ViewBuilder
    func macModalFrame(_ frame: MacModalFrame) -> some View {
        if frame.hugs {
            MacModalHugging(frame: frame) { self }
        } else {
            self.frame(width: frame.width, height: frame.maxHeight)
        }
    }
}

struct MacModalPanel<Content: View>: View {
    let size: MacModalSize
    var clearClose = false
    var layer = EscapeLayer.panel
    var motion = MacMotion.Surface.panel
    let identifier: String
    let closeIdentifier: String
    let close: () -> Void
    @ViewBuilder let content: Content

    @Environment(\.macWindowSize) private var windowSize
    @State private var escape = EscapePolicy.dismisses

    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: 12, style: .continuous) }

    var body: some View {
        let frame = size.frame(in: windowSize?.size ?? .zero)
        content
            .environment(\.escapeHostLayer, layer)
            .onPreferenceChange(EscapePolicyKey.self) { escape = $0 }
            .macModalFrame(frame)
            .paneOverflowProbe(identifier)
            .background(PalTokens.content, in: shape)
            .overlay(shape.strokeBorder(PalTokens.panelBorder, lineWidth: 1))
            .overlayPreferenceValue(MacPanelCloseKey.self, alignment: .topLeading) { override in
                if !override.hidden {
                    SheetGlassButton(clear: clearClose, escapes: false, accessibilityIdentifier: override.identifier ?? closeIdentifier, action: close)
                        .disabled(!escape.allowsClose)
                        .padding(.top, PalMetrics.macPanelCloseTopInset)
                        .padding(.leading, PalMetrics.macPanelCloseLeadingInset)
                }
            }
            .clipShape(shape)
            .shadow(color: .black.opacity(0.35), radius: 40, y: 18)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier(identifier)
            .palEscape(layer, policy: escape, dismiss: close)
            .padding(.top, frame.topAnchor ?? 0)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: frame.topAnchor == nil ? .center : .top)
            .macTransition(motion)
    }
}

struct MacModalActions: View {
    let isBusy: Bool
    let canConfirm: Bool
    let confirmTitle: LocalizedStringKey
    let busyTitle: LocalizedStringKey
    let cancelIdentifier: String
    let confirmIdentifier: String
    let onCancel: () -> Void
    let onConfirm: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            Spacer(minLength: 0)
            Button("Cancel", action: onCancel)
                .glassButtonStyle()
                .disabled(isBusy)
                .accessibilityIdentifier(cancelIdentifier)
            Button(action: onConfirm) {
                HStack(spacing: 6) {
                    if isBusy { ProgressView().controlSize(.small) }
                    Text(isBusy ? busyTitle : confirmTitle)
                }
            }
            .glassButtonStyle(prominent: true)
            .disabled(!canConfirm && !isBusy)
            .accessibilityIdentifier(confirmIdentifier)
        }
        .buttonBorderShape(.capsule)
    }
}

struct MacCaption: View {
    let text: Text

    init(_ text: LocalizedStringKey) { self.text = Text(text) }
    init(verbatim text: String) { self.text = Text(verbatim: text) }

    var body: some View {
        text
            .font(.subheadline)
            .foregroundStyle(PalTokens.textSecondary)
            .padding(.leading, 13)
            .padding(.bottom, 8)
    }
}

struct MacFootnote: View {
    let text: String
    var identifier: String?

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(PalTokens.textTertiary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 13)
            .padding(.top, 8)
            .accessibilityIdentifier(identifier ?? "macFootnote")
    }
}

struct MacCard<Content: View>: View {
    var identifier: String?
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) {
            Group(subviews: content) { rows in
                ForEach(rows) { row in
                    if row.id != rows.first?.id {
                        Rectangle()
                            .fill(PalTokens.divider)
                            .frame(height: 1)
                            .padding(.horizontal, 13)
                            .accessibilityHidden(true)
                    }
                    row
                }
            }
        }
            .padding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier(identifier ?? "macCard")
    }
}

struct MacRow<Trailing: View>: View {
    let title: String
    var subtitle: String?
    var subtitleColor = PalTokens.textSecondary
    var identifier: String
    @ViewBuilder let trailing: Trailing

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                    .font(.body)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(2)
                if let subtitle {
                    Text(subtitle)
                        .font(.subheadline)
                        .foregroundStyle(subtitleColor)
                        .lineLimit(3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 8)
            trailing
        }
        .padding(.horizontal, 13)
        .padding(.vertical, 12)
        .frame(minHeight: 44)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

struct MacMenuValue<Value: Hashable, Options: View>: View {
    let current: String
    @Binding var selection: Value
    let identifier: String
    @ViewBuilder let options: Options

    var body: some View {
        Menu {
            Picker(current, selection: $selection) { options }
                .pickerStyle(.inline)
                .labelsHidden()
        } label: {
            MacValueLabel(text: current)
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityIdentifier(identifier)
    }
}

struct MacValueLabel: View {
    let text: String

    var body: some View {
        HStack(spacing: 4) {
            Text(text)
            PalIcon("chevron.down", ink: .secondary).font(.caption.weight(.semibold)).imageScale(.small)
        }
        .font(.subheadline)
        .foregroundStyle(PalTokens.textPrimary)
        .padding(.horizontal, 12)
        .frame(minHeight: 27)
        .overlay(Capsule().strokeBorder(PalTokens.hairline, lineWidth: 1))
        .contentShape(Capsule())
    }
}

struct MacLoading: View {
    var body: some View {
        DelayedProgressView().controlSize(.small).frame(maxWidth: .infinity).padding(.vertical, 24)
    }
}

struct MacFailure: View {
    let message: String
    let retry: () -> Void

    var body: some View {
        MacCard {
            VStack(alignment: .leading, spacing: 10) {
                Text(message).font(.subheadline).foregroundStyle(PalTokens.textSecondary)
                Button("Try Again", action: retry).glassButtonStyle()
            }
            .padding(13)
        }
    }
}

struct MacEmptyRow: View {
    let text: LocalizedStringKey
    let identifier: String

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(PalTokens.textSecondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(13)
            .accessibilityIdentifier(identifier)
    }
}

struct MacRowAction {
    let title: String
    var prominent = false
    var checked = false
    let action: () -> Void

    @MainActor
    @ViewBuilder
    func view(identifier: String) -> some View {
        if checked {
            Button(action: action) {
                HStack(spacing: 4) {
                    PalIcon("checkmark", ink: .tertiary).font(.caption.weight(.semibold)).imageScale(.small)
                    Text(title).font(.subheadline)
                }
                .foregroundStyle(PalTokens.textTertiary)
                .frame(minHeight: 22)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(title))
            .accessibilityIdentifier(identifier)
        } else {
            Button(title, action: action)
                .glassButtonStyle(prominent: prominent)
                .accessibilityLabel(Text(title))
                .accessibilityIdentifier(identifier)
        }
    }
}
#endif
