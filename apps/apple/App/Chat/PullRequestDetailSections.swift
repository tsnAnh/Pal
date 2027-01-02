import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct PullRequestFailedChecks: View {
    let details: PullRequestDetails

    @Environment(\.hermesTheme) private var theme

    private var failed: [PullRequestCheck] {
        guard details.state == .open || details.state == .draft, case .runs(let runs) = details.checks else { return [] }
        return runs.filter { $0.result == .failed }
    }

    var body: some View {
        let checks = failed
        if !checks.isEmpty {
            SectionCaption(String(localized: "Failed checks", table: "PullRequestStatus"), accessibilityIdentifier: "pullRequestFailedCaption")
                .padding(.top, 14)
            GroupedCard(accessibilityIdentifier: "pullRequestFailedChecks") {
                ForEach(checks.indices, id: \.self) { index in
                    row(checks[index])
                }
            }
            .environment(\.groupedCardDividers, true)
        }
    }

    private func row(_ check: PullRequestCheck) -> some View {
        HStack(alignment: .top, spacing: 12) {
            PullRequestSymbol(standing: .failed(1))
            VStack(alignment: .leading, spacing: 3) {
                Text(verbatim: check.name)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                if let step = check.step {
                    Text(verbatim: step)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(Color(theme.palette.textTertiary))
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, PullRequestLayout.rowInset)
        .padding(.vertical, 12)
        .accessibilityElement(children: .combine)
    }
}

struct PullRequestFacts: View {
    let details: PullRequestDetails

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        SectionCaption(String(localized: "Details", table: "PullRequestStatus"), accessibilityIdentifier: "pullRequestFactsCaption")
            .padding(.top, 14)
        GroupedCard(accessibilityIdentifier: "pullRequestFacts") {
            fact(String(localized: "State", table: "PullRequestStatus"), PullRequestWording.state(details))
            fact(String(localized: "CI", table: "PullRequestStatus"), PullRequestWording.checks(PullRequestCheckSummary(details.checks)))
            fact(String(localized: "Repository", table: "PullRequestStatus"), details.repository)
            if let author = details.author {
                fact(String(localized: "Author", table: "PullRequestStatus"), author)
            }
            if let head = details.headBranch, let base = details.baseBranch {
                fact(String(localized: "Branch", table: "PullRequestStatus"), "\(head) → \(base)", design: .monospaced)
            }
            if let changes = PullRequestWording.changes(details) {
                fact(String(localized: "Changes", table: "PullRequestStatus"), changes)
            }
        }
        .environment(\.groupedCardDividers, true)
    }

    private func fact(_ label: String, _ value: String, design: Font.Design = .default) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
            Text(verbatim: value)
                .hermesText(.rowTitle)
                .fontDesign(design)
                .foregroundStyle(Color(theme.palette.textPrimary))
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, PullRequestLayout.rowInset)
        .padding(.vertical, 10)
        .accessibilityElement(children: .combine)
    }
}
