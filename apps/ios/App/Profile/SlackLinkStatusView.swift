import PalConnect
import PalDesign
import SwiftUI

struct SlackLinkStatusView: View {
    let model: SlackModel
    let page: SlackConnectedPage
    let close: () -> Void

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var sizeClass
    #endif

    private var footerLayout: StepFlowLayout {
        #if os(macOS)
        StepFlowLayout.stepper.footerLayout(at: dynamicTypeSize)
        #else
        StepFlowLayout(sizeClass: sizeClass).footerLayout(at: dynamicTypeSize)
        #endif
    }

    var body: some View {
        SetupChrome(title: String(localized: "\(model.displayName) in Slack"), accessibilityIdentifier: "slackConnectedPage", close: close) {
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                liveState
                notice
                Spacer(minLength: 0)
                footer
            }
        }
    }

    @ViewBuilder
    private var liveState: some View {
        if let problem = page.problem {
            StatusBlock(status: problem, isBusy: model.isReconnecting, identifierPrefix: "slackOffline", perform: reconnect)
        } else {
            StepFlowCalmView(copy: StepFlowCalmCopy(
                mark: page.state == .online ? .success : .spinner, title: page.title, body: page.sentence
            ))
        }
    }

    @ViewBuilder
    private var notice: some View {
        if let notice = model.notice {
            Text(notice)
                .hermesText(.rowSubtitle)
                .foregroundStyle(PalTokens.textSecondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, PalMetrics.screenMargin)
                .accessibilityIdentifier("slackNotice")
        }
    }

    private var footer: some View {
        Group {
            if footerLayout == .stacked {
                column
            } else {
                ViewThatFits(in: .horizontal) {
                    row
                    column
                }
            }
        }
        .setupFooter(fillsWidth: footerLayout.fillsWidth)
    }

    private var row: some View {
        HStack(spacing: SetupFooterMetrics.mac.buttonSpacing) {
            disconnect
            Spacer(minLength: 0)
            retry
            updateTokens
            primary
        }
    }

    private var column: some View {
        VStack(spacing: SetupFooterMetrics.buttons(fillsWidth: footerLayout.fillsWidth).buttonSpacing) {
            primary
            retry
            updateTokens
            disconnect
        }
    }

    @ViewBuilder
    private var primary: some View {
        if !page.offersReconnect {
            SetupButton(
                title: String(localized: "Done"), kind: .primary, fillsWidth: footerLayout.fillsWidth, identifier: "slackDoneButton",
                action: close
            )
            .keyboardShortcut(.defaultAction)
        } else if page.problem == nil {
            SetupButton(
                title: String(localized: "Reconnect"), kind: .primary, isBusy: model.isReconnecting,
                fillsWidth: footerLayout.fillsWidth, identifier: "slackOfflineAction", action: reconnect
            )
        }
    }

    @ViewBuilder
    private var retry: some View {
        if model.checkFailed {
            SetupButton(title: String(localized: "Retry"), fillsWidth: footerLayout.fillsWidth, identifier: "slackRetryButton") {
                Task { await model.recheck() }
            }
        }
    }

    private var updateTokens: some View {
        SetupButton(title: String(localized: "Update tokens"), fillsWidth: footerLayout.fillsWidth, identifier: "slackUpdateTokensButton") {
            model.beginUpdateTokens()
        }
        .disabled(model.isReconnecting)
    }

    private var disconnect: some View {
        SetupButton(title: String(localized: "Disconnect"), fillsWidth: footerLayout.fillsWidth, identifier: "slackDisconnectButton") {
            model.confirmsDisconnect = true
        }
        .disabled(model.isReconnecting)
    }

    private func reconnect() {
        Task { await model.reconnect() }
    }
}
