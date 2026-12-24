import ImageIO
import PalDesign
import SwiftUI

enum ReportMetrics {
    static var margin: CGFloat { PlatformVariant.pick(mac: 0, iOS: PalMetrics.screenMargin) }
    static var stackSpacing: CGFloat { PlatformVariant.pick(mac: 14, iOS: 16) }
    static var topPadding: CGFloat { PlatformVariant.pick(mac: 4, iOS: 8) }
    static var panelInset: CGFloat { PlatformVariant.pick(mac: 20, iOS: 0) }
    static let thumbnailWidth: CGFloat = 44
    static let thumbnailHeight: CGFloat = 70
    static let pillThumbnailWidth: CGFloat = 24
    static let pillThumbnailHeight: CGFloat = 38
}

struct ReportThumbnail: View {
    let data: Data?
    var width = ReportMetrics.thumbnailWidth
    var height = ReportMetrics.thumbnailHeight

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 7, style: .continuous)
        Group {
            if let image = Self.decoded(data) {
                Image(decorative: image, scale: 1)
                    .resizable()
                    .scaledToFill()
            } else {
                Color(theme.palette.chipFill)
            }
        }
        .frame(width: width, height: height)
        .clipShape(shape)
        .overlay(shape.strokeBorder(Color(theme.palette.cardStroke), lineWidth: 1))
        .accessibilityHidden(true)
    }

    private static func decoded(_ data: Data?) -> CGImage? {
        guard let data, let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        return CGImageSourceCreateImageAtIndex(source, 0, nil)
    }
}

struct ReportRows<Content: View>: View {
    let identifier: String
    @ViewBuilder let content: Content

    var body: some View {
        SettingsCard(identifier: identifier) { content }
            .environment(\.groupedCardDividers, true)
    }
}

struct ReportNote: View {
    let identifier: String
    let lead: String?
    let leadIsAlert: Bool
    let text: String

    @Environment(\.hermesTheme) private var theme

    init(identifier: String, lead: String? = nil, leadIsAlert: Bool = false, text: String) {
        self.identifier = identifier
        self.lead = lead
        self.leadIsAlert = leadIsAlert
        self.text = text
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
        composed
            .hermesText(.rowTitle)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .frame(maxWidth: .infinity, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .background(Color(theme.palette.chipFill), in: shape)
            .padding(.horizontal, ReportMetrics.margin)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier(identifier)
    }

    private var composed: Text {
        guard let lead else { return Text(text) }
        let head = Text(lead).foregroundStyle(Color(theme.palette.destructive))
        let leading = leadIsAlert ? head : Text(lead).bold()
        return leading + Text(text)
    }
}

struct ReportToggleRow: View {
    let title: String
    let caption: String
    @Binding var isOn: Bool
    let identifier: String
    var thumbnail: AnyView?

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: 12) {
            if let thumbnail { thumbnail }
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                Text(caption)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Toggle(title, isOn: $isOn)
                .labelsHidden()
                .palSwitch()
                .accessibilityIdentifier(identifier)
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, thumbnail == nil ? 10 : 12)
        .frame(minHeight: SettingsSurface.rowMinHeight)
    }
}

struct ReportLinkRow: View {
    let title: String
    let caption: String
    let identifier: String
    let action: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                    Text(title)
                        .hermesText(.rowTitle)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                    Text(caption)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                PalIcon("chevron.right", ink: .tertiary)
                    .font(.ramp(iOS: .subheadline, mac: .caption))
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .padding(.vertical, 10)
            .frame(minHeight: SettingsSurface.rowMinHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(identifier)
    }
}

struct ReportFactRow: View {
    let title: String
    let text: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
            Text(title)
                .hermesText(.rowTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
            Text(text)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, 10)
    }
}

struct ReportAction: Identifiable {
    let title: String
    let identifier: String
    var prominent = false
    var busy = false
    var enabled = true
    var isCancel = false
    let run: () -> Void

    var id: String { identifier }
}

struct ReportActionBar: View {
    let actions: [ReportAction]

    var body: some View {
        #if os(macOS)
        HStack(spacing: 10) {
            Spacer(minLength: 0)
            ForEach(actions) { action in
                Button(action: action.run) {
                    HStack(spacing: 6) {
                        if action.busy { ProgressView().controlSize(.small) }
                        Text(action.title)
                    }
                }
                .glassButtonStyle(prominent: action.prominent)
                .disabled(!action.enabled && !action.busy)
                .allowsHitTesting(!action.busy)
                .accessibilityIdentifier(action.identifier)
            }
        }
        .padding(.horizontal, ReportMetrics.panelInset)
        .padding(.bottom, ReportMetrics.panelInset - 4)
        .padding(.top, 8)
        #else
        if let action = actions.last(where: { !$0.isCancel }) ?? actions.last {
            if action.prominent || action.busy {
                SheetBottomButton(action.title, isBusy: action.busy, isEnabled: action.enabled, accessibilityIdentifier: action.identifier, action: action.run)
            } else {
                Button(action: action.run) { Text(action.title).frame(maxWidth: .infinity, maxHeight: .infinity) }
                    .glassButtonStyle()
                    .frame(height: PalMetrics.createButtonHeight)
                    .accessibilityIdentifier(action.identifier)
            }
        }
        #endif
    }
}

struct ReportScroll<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: ReportMetrics.stackSpacing) { content }
                .padding(.horizontal, ReportMetrics.panelInset)
                .padding(.top, ReportMetrics.topPadding)
                .padding(.bottom, 16)
        }
        .scrollIndicators(.hidden)
        .scrollDismissesKeyboard(.interactively)
    }
}

extension View {
    func reportBottomBar(_ actions: [ReportAction]) -> some View {
        modifier(ReportBottomBar(actions: actions))
    }
}

private struct ReportBottomBar: ViewModifier {
    let actions: [ReportAction]

    func body(content: Content) -> some View {
        #if os(macOS)
        VStack(spacing: 0) {
            content
            if !actions.isEmpty { ReportActionBar(actions: actions) }
        }
        #else
        if actions.isEmpty {
            content
        } else {
            content
                .sheetBottomAction(keyboardUp: false) { ReportActionBar(actions: actions) }
                .palKeyboardClearance()
        }
        #endif
    }
}
