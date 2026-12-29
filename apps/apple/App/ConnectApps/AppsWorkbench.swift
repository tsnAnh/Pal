import PalConnect
import PalDesign
import SwiftUI

struct AppsWorkbench<Header: View>: View {
    @Bindable var model: ConnectAppsModel
    let reservesCloseButton: Bool
    @ViewBuilder let header: (CGFloat) -> Header

    @FocusState private var searchFocused: Bool

    private static var chipsAnchor: String { "appsChipsAnchor" }

    var body: some View {
        let workbench = model.workbench
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    top
                    resume
                    if model.trimmedQuery.isEmpty {
                        browse(workbench, proxy: proxy)
                    } else {
                        search(workbench)
                    }
                }
                .padding(.bottom, AppsMetrics.margin)
            }
            .scrollIndicators(.automatic)
            .scrollDismissesKeyboard(.interactively)
        }
        #if os(iOS)
        .palSoftScrollEdge(for: [.top, .bottom])
        .palSafeAreaBar(edge: .bottom, spacing: 0) { phoneSearch }
        #endif
    }

    @ViewBuilder
    private var top: some View {
        #if os(macOS)
        HStack(spacing: 14) {
            Text("Apps")
                .font(.title2.bold())
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
                .fixedSize()
                .padding(.leading, AppsMetrics.margin)
                .accessibilityAddTraits(.isHeader)
            header(14)
        }
        .padding(.top, reservesCloseButton ? MacMetrics.topBarHeight : AppsMetrics.margin)
        .padding(.bottom, 14)
        #else
        header(AppsMetrics.margin).padding(.bottom, 14)
        #endif
    }

    @ViewBuilder
    private var resume: some View {
        if model.trimmedQuery.isEmpty, let offer = model.resumeOffer {
            SetupResumeBanner(offer: offer) { model.continueSetup(offer) }
                .padding(.horizontal, AppsMetrics.margin)
                .padding(.bottom, 12)
        }
    }

    private var isLoading: Bool { model.phase == .loading && model.catalog.apps.isEmpty }

    private var hasNoCatalog: Bool { model.refreshFailed || model.phase == .unavailable }

    private var devicesLoading: Bool { model.devices.thisDevice.rows.allSatisfy { $0.state == .unknown } }

    @ViewBuilder
    private func browse(_ workbench: ConnectWorkbench, proxy: ScrollViewProxy) -> some View {
        desk(workbench, proxy: proxy)
        if devicesLoading {
            AppsPermissionStripSkeleton(title: model.devices.thisDevice.title)
        } else {
            AppsPermissionStrip(section: model.devices.thisDevice, devices: model.devices) { model.selectChip(.thisDevice) }
        }
        if !isLoading, !hasNoCatalog { addApps(workbench) }
        Color.clear.frame(height: AppsMetrics.blockGap).id(Self.chipsAnchor)
        queryField
        if isLoading {
            AppsChipsSkeleton()
            AppsShelfSkeleton()
            AppsShelfSkeleton()
        } else {
            AppsChips(model: model, bar: workbench.chips, active: workbench.chip, reduced: hasNoCatalog)
            catalog(workbench)
        }
    }

    @ViewBuilder
    private func addApps(_ workbench: ConnectWorkbench) -> some View {
        AppsBlockTitle(title: String(localized: "Add apps", table: "PermissionAccess"), identifier: "connectAppsAddTitle")
        if workbench.chip == .all, model.trimmedQuery.isEmpty, !workbench.unpermitted.isEmpty {
            AppsListCard { AppsAppRows(entries: workbench.unpermitted, model: model) }
        }
    }

    @ViewBuilder
    private func desk(_ workbench: ConnectWorkbench, proxy: ScrollViewProxy) -> some View {
        let spec = model.slackTarget?.spec
        if isLoading {
            AppsDeskSkeleton()
        } else if model.phase == .unavailable {
            EmptyView()
        } else if workbench.desk.isEmpty {
            AppsEmptyDesk(botName: model.botName, spec: spec) { startAdding(proxy) }
        } else {
            AppsDesk(
                botName: model.botName, spec: spec, entries: workbench.desk, needsSignIn: workbench.needsSignIn,
                open: { model.tapDeskApp($0) }, add: { startAdding(proxy) }, showAll: { model.showInstalled() }
            )
        }
    }

    @ViewBuilder
    private func catalog(_ workbench: ConnectWorkbench) -> some View {
        let _ = model.noteListRendered() // swiftlint:disable:this redundant_discardable_let
        switch workbench.chip {
        case .thisDevice:
            AppsDeviceList(section: model.devices.thisDevice, devices: model.devices)
        case .category:
            if let group = workbench.sections.first { AppsCategoryList(group: group, model: model) }
        case .all:
            if hasNoCatalog {
                AppsFailure { Task { await model.reload() } }
            } else {
                ForEach(workbench.sections) { group in
                    AppsShelf(group: group, perform: { performAction($0) }, seeAll: { model.showSection(group.section) })
                }
            }
        }
        if !hasNoCatalog { AppsLower(model: model) }
    }

    @ViewBuilder
    private func search(_ workbench: ConnectWorkbench) -> some View {
        queryField
        if workbench.sections.isEmpty, workbench.skills.isEmpty {
            ConnectNoResults(query: model.trimmedQuery) { model.addCustomConnector() }
        } else {
            AppsResultsList(group: workbench.sections.first, skills: workbench.skills, model: model)
        }
    }

    @ViewBuilder
    private var queryField: some View {
        #if os(macOS)
        ConnectQueryField(text: $model.query, focus: $searchFocused)
            .padding(.horizontal, AppsMetrics.margin)
            .padding(.bottom, 10)
        #endif
    }

    #if os(iOS)
    private var phoneSearch: some View {
        PalGlassContainer {
            ClearGlassSearchField(
                text: $model.query, prompt: String(localized: "Search across apps and skills"),
                accessibilityLabel: String(localized: "Search apps and skills"), accessibilityIdentifier: "connectAppsSearch",
                height: 46, focus: $searchFocused
            )
        }
        .shadow(color: Color.black.opacity(0.16), radius: 14, y: 4)
        .padding(.horizontal, PalMetrics.screenMargin)
        .padding(.vertical, 8)
    }
    #endif

    private func performAction(_ entry: ConnectDeskEntry) {
        model.performRowAction(entry.app, state: entry.row.state)
    }

    private func startAdding(_ proxy: ScrollViewProxy) {
        model.selectChip(.all)
        withAnimation(.easeInOut(duration: 0.25)) { proxy.scrollTo(Self.chipsAnchor, anchor: .top) }
        searchFocused = true
    }
}
