import PalDesign
import SwiftUI

extension ConnectionView {
    private var showsLocalEngineSetup: Bool {
        #if os(macOS)
        switch model.localEngine.state {
        case .detecting, .removing, .ready: false
        default: true
        }
        #else
        false
        #endif
    }

    @ViewBuilder
    var localEngineLink: some View {
        #if os(macOS)
        if showsLocalEngineSetup {
            Button("No server? Run Pal on this Mac.") { model.localEngine.presentSetup() }
                .buttonStyle(.link)
                .font(.body)
                .disabled(model.isBusy)
                .padding(.top, SignInMetrics.linkTop)
                .accessibilityIdentifier("localEngineSetupButton")
        }
        #endif
    }

    @ViewBuilder
    var localEngineRunningCard: some View {
        #if os(macOS)
        if case .ready = model.localEngine.state {
            LocalEngineRunningCard(engine: model.localEngine, isBusy: model.isBusy)
                .padding(.bottom, SignInMetrics.headingBottom)
        }
        #endif
    }
}

#if os(macOS)
private struct LocalEngineRunningCard: View {
    let engine: LocalEngineModel
    let isBusy: Bool

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: SignInMetrics.rowSpacing) {
            Circle()
                .fill(Color(theme.palette.workingDot))
                .frame(width: 8, height: 8)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text("Pal is running on this Mac")
                    .font(.body.weight(.semibold))
                    .foregroundStyle(PalTokens.textPrimary)
                Text("Ready to sign in")
                    .font(.subheadline)
                    .foregroundStyle(PalTokens.textSecondary)
            }
            Spacer(minLength: 8)
            PrimaryCapsuleButton(title: String(localized: "Continue"), isBusy: engine.isSigningIn, fillsWidth: false) {
                Task { await engine.continueWithRunningEngine() }
            }
            .disabled(isBusy || engine.isSigningIn)
            .accessibilityIdentifier("localEngineContinue")
        }
        .padding(12)
        .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous).strokeBorder(PalTokens.panelBorder, lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("localEngineRunningCard")
    }
}
#endif

extension View {
    @ViewBuilder
    func localEngineSetup(_ model: ConnectionModel) -> some View {
        #if os(macOS)
        self
            .overlay { LocalEngineSetupHost(engine: model.localEngine) }
            .task { await model.localEngine.detect() }
        #else
        self
        #endif
    }
}
