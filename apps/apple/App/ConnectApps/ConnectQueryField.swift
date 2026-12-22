import PalDesign
import SwiftUI

#if os(macOS)
struct ConnectQueryField: View {
    @Binding var text: String
    var focus: FocusState<Bool>.Binding

    var body: some View {
        HStack(spacing: 8) {
            PalIcon("magnifyingglass", ink: .secondary)
                .font(.subheadline)
                .accessibilityHidden(true)
            PalTextField(
                String(localized: "Search apps and skills"), text: $text, prompt: Text("Search across apps and skills")
            )
            .font(.body)
            .foregroundStyle(PalTokens.textPrimary)
            .autocorrectionDisabled()
            .focused(focus)
            .accessibilityIdentifier("connectAppsSearch")
            if !text.isEmpty {
                Button { text = "" } label: {
                    PalIcon("xmark.circle.fill", ink: .tertiary)
                        .font(.subheadline)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text("Clear search"))
                .accessibilityIdentifier("connectAppsSearchClear")
            }
        }
        .padding(.horizontal, 9)
        .frame(maxWidth: .infinity, minHeight: 30)
        .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay {
            if focus.wrappedValue { RoundedRectangle(cornerRadius: 9, style: .continuous).strokeBorder(PalTokens.link.opacity(0.55), lineWidth: 2) }
        }
    }
}
#endif

struct ConnectNoResults: View {
    let query: String
    let addCustom: () -> Void

    var body: some View {
        VStack(spacing: 8) {
            PalIcon("magnifyingglass", ink: .tertiary)
                .font(.largeTitle)
                .padding(.bottom, 4)
                .accessibilityHidden(true)
            Text("No results for “\(query)”")
                .font(.ramp(iOS: .title3, mac: .title3, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.center)
            Text("Try another word, or add a custom connector.")
                .font(.ramp(iOS: .subheadline, mac: .body))
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
            Button(action: addCustom) { Text("Add a custom connector") }
                .glassButtonStyle()
                .padding(.top, 8)
                .accessibilityIdentifier("addCustomConnectorButton")
        }
        .frame(maxWidth: .infinity)
        .padding(.top, ConnectMetrics.noResultsTop)
        .padding(.horizontal, PalMetrics.screenMargin)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectAppsNoMatches")
    }
}
