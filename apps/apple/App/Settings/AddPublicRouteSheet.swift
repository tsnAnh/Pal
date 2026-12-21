import PalBotProfile
import PalDesign
import SwiftUI

struct AddPublicRouteSheet: View {
    let model: WebhookRoutesModel
    let close: () -> Void

    @State private var draft = WebhookRouteDraft()
    @State private var hasOwnSecret = false
    @State private var copied = false
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        SheetChrome(
            title: "Add a public address", accessibilityIdentifier: "publicAccessAddSheet", onLeading: close,
            trailing: {
                if model.issuedSecret == nil, !hasOwnSecret {
                    Button {
                        Task { _ = await model.add(draft, typedSecret: nil) }
                    } label: {
                        HStack(spacing: 6) {
                            if model.addState == .saving { ProgressView().controlSize(.small) }
                            Text("Create")
                        }
                    }
                    .glassButtonStyle(prominent: true)
                    .disabled(!draft.isComplete || model.addState == .saving)
                    .accessibilityIdentifier("publicAccessCreateButton")
                }
            },
            content: {
                ScrollView {
                    VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
                        if let secret = model.issuedSecret {
                            issued(secret)
                        } else {
                            form
                        }
                    }
                }
                .scrollDismissesKeyboard(.interactively)
            }
        )
        .palEscapePolicy(EscapePolicy(blocking: .unsavedInput, when: model.issuedSecret == nil && draft != WebhookRouteDraft()))
    }

    @ViewBuilder
    private var form: some View {
        GroupedCard(accessibilityIdentifier: "publicAccessAddFields") {
            field("Name", text: $draft.name, identifier: "publicAccessNameField")
            field("Events (optional)", text: $draft.eventsText, identifier: "publicAccessEventsField")
        }
        CardFootnote(
            "The name becomes part of the address. List events separated by commas, or leave it empty to accept every event.",
            accessibilityIdentifier: "publicAccessAddFootnote")
        GroupedCard(accessibilityIdentifier: "publicAccessSecretCard") {
            SettingsRow.toggle(
                "I already have a signing secret", isOn: $hasOwnSecret, accessibilityIdentifier: "publicAccessOwnSecretToggle")
        }
        if hasOwnSecret {
            SecretEntryView(
                connectorName: "Signing secret",
                accountLabel: draft.trimmedName,
                purpose: String(localized: "Paste the signing secret you set in GitHub. It is saved on your computer and can't be read back."),
                fieldLabel: "Signing secret",
                state: entryState,
                identifiers: SecretEntryIdentifiers(
                    field: "publicAccessSecretField", submit: "publicAccessSecretSave",
                    cancel: "publicAccessSecretCancel", status: "publicAccessSecretStatus"
                ),
                onSubmit: { value in
                    guard draft.isComplete else { return }
                    Task { if await model.add(draft, typedSecret: value) { close() } }
                },
                onCancel: close
            )
            .padding(.horizontal, PalMetrics.screenMargin)
        } else {
            CardFootnote(
                "Pal will make a signing secret for you and show it once.", accessibilityIdentifier: "publicAccessGenerateNote")
        }
        if case .failed(let text) = model.addState, !hasOwnSecret {
            CardFootnote(text, accessibilityIdentifier: "publicAccessAddFailure")
        }
    }

    private var entryState: SecretEntryState {
        switch model.addState {
        case .idle: .idle
        case .saving: .submitting
        case .failed(let text): .failure(text)
        }
    }

    private func field(_ title: String, text: Binding<String>, identifier: String) -> some View {
        PalTextField(title, text: text)
            .neverAutocapitalized()
            .autocorrectionDisabled()
            .hermesText(.rowTitle)
            .foregroundStyle(Color(theme.palette.textPrimary))
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .accessibilityIdentifier(identifier)
    }

    @ViewBuilder
    private func issued(_ secret: String) -> some View {
        GroupedCard(accessibilityIdentifier: "publicAccessSecretIssued") {
            Text(secret)
                .font(.system(.body, design: .monospaced))
                .foregroundStyle(PalTokens.textPrimary)
                .textSelection(.enabled)
                .padding(.horizontal, PalMetrics.rowInset)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("publicAccessIssuedSecret")
            HStack {
                Button {
                    Pasteboard.string = secret
                    copied = true
                } label: {
                    Text(copied ? "Copied" : "Copy")
                }
                .glassButtonStyle(prominent: true)
                .accessibilityIdentifier("publicAccessCopySecret")
                Button("Done", action: close)
                    .glassButtonStyle()
                    .accessibilityIdentifier("publicAccessSecretDone")
            }
            .padding(.horizontal, PalMetrics.rowInset)
            .padding(.bottom, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        CardFootnote(PublicAccessCopy.secretNote, accessibilityIdentifier: "publicAccessSecretNote")
    }
}
