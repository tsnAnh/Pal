import PalAuth
import PalDesign
import SwiftUI

struct ConnectionView: View {
    @Bindable var model: ConnectionModel

    @FocusState var focus: SignInField?

    @Environment(\.hermesTheme) var theme
    @Environment(\.dynamicTypeSize) var typeSize

    var issue: SignInIssue? {
        if case .failed(let message) = model.phase { return .credentials(message) }
        switch model.discovery {
        case .unreachable: return .address(String(localized: "Pal couldn't reach this server. Check the address and that the server is running."))
        case .noMethods: return .address(String(localized: "This server has no Pal account sign-in. Set up a username and password on it first."))
        default: return nil
        }
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 0) {
                localEngineRunningCard
                SignInHeading()
                form
                primaryButton
                    .padding(.top, SignInMetrics.buttonTop)
                localEngineLink
                Text("By continuing, you connect Pal to your own server and sign in with your Pal account.")
                    .font(.ramp(iOS: .footnote, mac: .caption))
                    .foregroundStyle(PalTokens.textTertiary)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, SignInMetrics.footnoteTop)
            }
            .frame(maxWidth: SignInMetrics.columnWidth)
            .padding(.horizontal, SignInMetrics.pageMargin)
            .padding(.top, SignInMetrics.topPadding)
            .padding(.bottom, SignInMetrics.buttonTop)
            .frame(maxWidth: .infinity)
            .contentShape(Rectangle())
            .onTapGesture { focus = nil }
        }
        .scrollBounceBehavior(.basedOnSize)
        .scrollDismissesKeyboard(.interactively)
        .palScreenBackground(background)
        .animation(.snappy, value: model.discovery)
        .animation(.snappy, value: model.account != nil)
        .onChange(of: model.phase) { _, phase in
            guard case .failed = phase, model.account != nil else { return }
            focus = .password
        }
        .localEngineSetup(model)
        .accessibilityIdentifier("signInScreen")
    }

    private var background: Color {
        #if os(macOS)
        PalTokens.content
        #else
        Color(theme.palette.sheetBackground)
        #endif
    }

    func issueText(_ message: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            PalIcon("exclamationmark.triangle.fill", ink: .destructive)
                .accessibilityHidden(true)
            Text(message)
                .foregroundStyle(Color(theme.palette.destructive))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("errorLabel")
        }
        .font(.ramp(iOS: .footnote, mac: .subheadline))
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, SignInMetrics.messageTop)
    }

    var addressInput: some View {
        PalTextField("Pal address", text: $model.baseURLText, prompt: Text(verbatim: SignInCopy.addressPlaceholder))
            .labelsHidden()
            .urlEntry()
            .focused($focus, equals: .address)
            .submitLabel(model.account == nil ? .go : .next)
            .onSubmit {
                if model.account != nil { focus = .username } else { submit() }
            }
            .onChange(of: model.baseURLText, initial: true) { model.addressChanged() }
            .accessibilityIdentifier("baseURLField")
    }

    var usernameInput: some View {
        PalTextField("Username", text: $model.username, prompt: Text("Username"))
            .labelsHidden()
            .textContentType(.username)
            .autocorrectionDisabled()
            #if os(iOS)
            .textInputAutocapitalization(.never)
            #endif
            .focused($focus, equals: .username)
            .submitLabel(.next)
            .onSubmit { focus = .password }
            .accessibilityIdentifier("usernameField")
    }

    var passwordInput: some View {
        PalTextField("Password", text: $model.password, prompt: Text("Password"), isSecure: true)
            .labelsHidden()
            .textContentType(.password)
            .focused($focus, equals: .password)
            .submitLabel(.go)
            .onSubmit { submit() }
            .accessibilityIdentifier("passwordField")
    }

    @ViewBuilder
    var discoveryStatus: some View {
        switch model.discovery {
        case .checking:
            ProgressView()
                .controlSize(.small)
                .accessibilityLabel(Text("Checking"))
                .accessibilityIdentifier("addressChecking")
        case .ready:
            PalIcon("checkmark", ink: .secondary)
                .font(.ramp(iOS: .footnote, mac: .caption, weight: .semibold))
                .accessibilityLabel(Text("Server found"))
        case .unreachable, .noMethods:
            PalIcon("exclamationmark.triangle.fill", ink: .destructive)
                .font(.ramp(iOS: .body, mac: .caption))
                .accessibilityHidden(true)
        default:
            EmptyView()
        }
    }
}

extension ConnectionView {
    private var primaryTitle: String {
        if model.isBusy { return String(localized: "Signing in") }
        switch model.discovery {
        case .unknown, .checking: return String(localized: "Continue")
        case .unreachable, .noMethods: return String(localized: "Try again")
        case .ready: return String(localized: "Sign in")
        }
    }

    private var primaryEnabled: Bool {
        if model.isBusy { return false }
        switch model.discovery {
        case .unknown, .checking: return false
        default: return true
        }
    }

    func submit() {
        guard primaryEnabled else { return }
        switch model.discovery {
        case .ready:
            guard let account = model.account else { return }
            focus = nil
            Task { await model.signIn(with: account) }
        case .unreachable, .noMethods:
            model.retryDiscovery()
        default:
            break
        }
    }

    private var primaryButton: some View {
        PrimaryCapsuleButton(title: primaryTitle, isBusy: model.isBusy, action: submit)
            .disabled(!primaryEnabled)
            .accessibilityIdentifier("signInButton")
    }
}

enum SignInField: Hashable {
    case address
    case username
    case password
}

enum SignInIssue: Equatable {
    case address(String)
    case credentials(String)

    var addressMessage: String? {
        if case .address(let message) = self { message } else { nil }
    }

    var credentialsMessage: String? {
        if case .credentials(let message) = self { message } else { nil }
    }
}

enum SignInCopy {
    static let addressPlaceholder = "https://your-host.tailnet.ts.net"
}
