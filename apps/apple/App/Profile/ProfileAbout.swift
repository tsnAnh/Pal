import PalDesign
import SwiftUI

struct ProfileAbout: View {
    let text: String
    let font: Font
    let lineLimit: Int
    let alignment: TextAlignment

    @State private var expanded = false
    @State private var clampedHeight: CGFloat = 0
    @State private var fullHeight: CGFloat = 0

    private var truncates: Bool { fullHeight > clampedHeight + 1 }
    private var horizontalAlignment: HorizontalAlignment { alignment == .center ? .center : .leading }

    var body: some View {
        VStack(alignment: horizontalAlignment, spacing: 2) {
            Text(text)
                .font(font)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(alignment)
                .lineLimit(expanded ? nil : lineLimit)
                .fixedSize(horizontal: false, vertical: true)
                .onGeometryChange(for: CGFloat.self, of: \.size.height) { if !expanded { clampedHeight = $0 } }
                .background(alignment: .top) {
                    Text(text)
                        .font(font)
                        .multilineTextAlignment(alignment)
                        .fixedSize(horizontal: false, vertical: true)
                        .hidden()
                        .onGeometryChange(for: CGFloat.self, of: \.size.height) { fullHeight = $0 }
                }
                .accessibilityIdentifier("profileAbout")
            if truncates, !expanded {
                Button("More") { withAnimation(.snappy(duration: 0.2)) { expanded = true } }
                    .font(.subheadline)
                    .foregroundStyle(PalTokens.link)
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("profileAboutMore")
            }
        }
    }
}
