import PalBotProfile
import PalDesign
import SwiftUI

struct ClaudeLoginContent: View {
    let model: ClaudeLoginModel

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        switch model.phase {
        case .loading:
            loading
        case .failed:
            FailureCard(message: ClaudeLoginCopy.loadFailure, identifier: "claudeLoginFailure") {
                Task { await model.retry() }
            }
        case .ready(let state):
            ready(state)
        }
    }

    @ViewBuilder
    private var loading: some View {
        #if os(macOS)
        SettingsCard(identifier: "claudeLoginLoading") { MacLoading() }
        #else
        DelayedProgressView().frame(maxWidth: .infinity).padding(.top, 24).accessibilityIdentifier("claudeLoginLoading")
        #endif
    }

    @ViewBuilder
    private func ready(_ state: ClaudeLoginState) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            ClaudeLoginHero(state: state, isRemoving: model.isRemoving, begin: model.beginEntry)
            if let notice = model.notice {
                Text(notice)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.destructive))
                    .frame(maxWidth: .infinity, alignment: .center)
                    .padding(.horizontal, PalMetrics.screenMargin)
                    .accessibilityIdentifier("claudeLoginNotice")
            }
        }
        if state.canRemove {
            SettingsCard(identifier: "claudeLoginRemoveCard") {
                SettingsRow(
                    title: String(localized: "Remove"),
                    valueView: model.isRemoving ? AnyView(ProgressView().controlSize(.small)) : nil,
                    role: .destructive, accessibilityIdentifier: "claudeLoginRemove",
                    action: { model.pendingRemoval = true }
                )
                .disabled(model.isRemoving)
            }
        }
    }
}

struct ClaudeLoginHero: View {
    let state: ClaudeLoginState
    let isRemoving: Bool
    let begin: () -> Void

    var body: some View {
        #if os(macOS)
        SettingsCard(identifier: "claudeLoginCard") {
            HStack(spacing: 16) {
                ClaudeLoginMark(state: state)
                VStack(alignment: .leading, spacing: 2) { texts(alignment: .leading) }
                Spacer(minLength: 8)
                if let title = state.actionTitle {
                    Button(title, action: begin)
                        .glassButtonStyle(prominent: true)
                        .disabled(isRemoving)
                        .accessibilityIdentifier("claudeLoginSignIn")
                }
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .padding(.vertical, SettingsSurface.rowVerticalPadding)
        }
        #else
        VStack(spacing: 10) {
            ClaudeLoginMark(state: state)
            VStack(spacing: 4) { texts(alignment: .center) }
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, PalMetrics.screenMargin)
        #endif
    }

    @ViewBuilder
    private func texts(alignment: TextAlignment) -> some View {
        Text(state.headline)
            .font(.ramp(iOS: .title3, mac: .headline, weight: .semibold))
            .foregroundStyle(PalTokens.textPrimary)
            .accessibilityIdentifier("claudeLoginState")
        Text(state.footnote)
            .hermesText(.rowSubtitle)
            .foregroundStyle(PalTokens.textSecondary)
            .multilineTextAlignment(alignment)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("claudeLoginFootnote")
    }
}

struct ClaudeLoginMark: View {
    let state: ClaudeLoginState

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        BrandLogoTile(asset: "ProviderLogos/anthropic", monogram: "A", size: .hero)
            .overlay(alignment: .bottomTrailing) { badge.offset(x: 5, y: 5) }
    }

    private var badge: some View {
        PalIcon(symbol, ink: .custom(PalTokens.inverseText))
            .font(.caption2.weight(.bold))
            .frame(width: 22, height: 22)
            .background(tone.solid, in: Circle())
            .padding(3)
            .background(Color(ringColor), in: Circle())
            .accessibilityHidden(true)
    }

    private var tone: PalTone {
        switch state {
        case .pastedToken, .claudeCode: .good
        case .notWorking: .bad
        case .notSignedIn, .unavailable: .neutral
        }
    }

    private var symbol: String {
        switch state {
        case .pastedToken, .claudeCode: "checkmark"
        case .notWorking: "exclamationmark"
        case .notSignedIn, .unavailable: "minus"
        }
    }

    private var ringColor: RGB {
        #if os(macOS)
        theme.palette.groupedCard
        #else
        theme.palette.sheetBackground
        #endif
    }
}
