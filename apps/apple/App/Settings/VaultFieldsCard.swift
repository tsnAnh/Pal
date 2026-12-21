import PalDesign
import SwiftUI

enum VaultFieldSet {
    case login
    case apiKey
    case nameOnly
}

struct VaultFieldsCard: View {
    let fields: VaultFieldSet
    let identifier: String
    let label: Binding<String>
    let website: Binding<String>
    let loginIdentifier: Binding<String>
    let secret: Binding<String>

    var body: some View {
        GroupedCard(accessibilityIdentifier: identifier) {
            VaultTextRow(title: "Name", text: label, identifier: "vaultNameField")
            switch fields {
            case .login:
                VaultTextRow(title: "Website", text: website, identifier: "vaultWebsiteField", content: .URL)
                VaultTextRow(title: "Email, phone or username", text: loginIdentifier, identifier: "vaultIdentifierField")
                VaultPasswordRow(title: "Password", text: secret, identifier: "vaultPasswordField")
            case .apiKey:
                SecretField("API key", text: secret, identifier: "vaultAPIKeyField")
                    .modifier(VaultFieldStyle())
            case .nameOnly:
                EmptyView()
            }
        }
    }
}

private struct VaultFieldStyle: ViewModifier {
    @Environment(\.hermesTheme) private var theme

    func body(content: Content) -> some View {
        content
            .hermesText(.rowTitle)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
    }
}

private struct VaultTextRow: View {
    let title: String
    let text: Binding<String>
    let identifier: String
    var content: PlatformTextContentType?

    var body: some View {
        PalTextField(title, text: text)
            .textContentType(content)
            .neverAutocapitalized()
            .autocorrectionDisabled()
            .modifier(VaultFieldStyle())
            .accessibilityIdentifier(identifier)
    }
}

private struct VaultPasswordRow: View {
    let title: String
    let text: Binding<String>
    let identifier: String

    var body: some View {
        PalTextField(title, text: text, isSecure: true)
            .textContentType(.oneTimeCode)
            .modifier(VaultFieldStyle())
            .accessibilityIdentifier(identifier)
    }
}
