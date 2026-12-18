import PalBotProfile
import PalDesign
import QuickLook
import SwiftUI

struct LibraryView: View {
    @State private var model: LibraryModel
    private let showsChrome: Bool
    private let filters: [LibraryFilter]

    @Environment(\.hermesTheme) private var theme

    init(model: LibraryModel, showsChrome: Bool = true, filters: [LibraryFilter] = LibraryFilter.allCases) {
        _model = State(initialValue: model)
        self.showsChrome = showsChrome
        self.filters = filters
    }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                chips
                content
                loadMoreSentinel
            }
            .padding(.bottom, 32)
            .padding(.leading, showsChrome ? 0 : 12)
            .padding(.trailing, showsChrome ? 0 : 15)
        }
        .palSoftScrollEdge(for: .top)
        .background {
            if showsChrome { Color(theme.palette.sheetBackground).ignoresSafeArea() }
        }
        .accessibilityIdentifier("libraryScreen")
        .palPrincipalToolbarItem(isPresented: showsChrome) {
            Text("Library")
                .hermesText(.sheetTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("libraryTitle")
        }
        .toolbarTitleDisplayMode(.inline)
        .task { model.start() }
        .onDisappear { model.stop() }
        .inAppBrowser(url: $model.safariURL)
        .quickLookPreview($model.previewURL)
        .onChange(of: model.previewURL) { model.cleanUpPreview() }
        .macAlert(isPresented: Binding(get: { model.previewFailed }, set: { if !$0 { model.dismissPreviewFailure() } })) {
            MacDialogContent(
                String(localized: "This item can't be opened right now"),
                actions: [MacDialogAction(String(localized: "OK"), role: .cancel)]
            )
        }
    }

    @ViewBuilder
    private var chips: some View {
        if showsChrome { standardChips } else { MacLibraryChips(filters: filters, selection: $model.filter) }
    }

    private var standardChips: some View {
        FilterChipBar(
            items: filters.map { FilterChipItem(id: $0, title: $0.title) },
            selection: $model.filter,
            accessibilityIdentifier: "libraryFilter"
        )
        .padding(.bottom, LibraryMetrics.chipsToContent)
    }

    @ViewBuilder
    private var readySections: some View {
        if showsChrome {
            ForEach(model.sections) { section in standardSection(section) }
        } else {
            ForEach(model.macItems) { item in macItem(item) }
        }
    }

    @ViewBuilder
    private var loadMoreSentinel: some View {
        switch model.pagination {
        case .more(let cursor), .loading(let cursor, _):
            Color.clear
                .frame(height: 1)
                .accessibilityHidden(true)
                .onAppear { model.loadMore() }
                .id(cursor)
        case .failed:
            LibraryLoadMoreFailedFooter(showsChrome: showsChrome, retry: model.retryLoadMore)
        case .end:
            EmptyView()
        }
    }

    private var spinnerDelay: Duration {
        if case .loading(_, .retry) = model.pagination { .zero } else { LoadingPolicy.silentWindow }
    }

    @ViewBuilder
    private var content: some View {
        switch model.phase {
        case .loading:
            DelayedProgressView()
                .padding(.top, 80)
                .accessibilityIdentifier("libraryLoading")
        case .failed:
            LibraryNotice(
                title: String(localized: "Couldn't load your library"),
                message: String(localized: "Check your connection and try again."),
                actionTitle: String(localized: "Try again"),
                action: model.retry,
                accessibilityIdentifier: "libraryFailed"
            )
        case .ready where model.isEmpty:
            LibraryNotice(
                title: model.isIndexing ? String(localized: "Building your library") : String(localized: "Nothing here yet"),
                message: String(localized: "Links, images and files from your chats with this Bot show up here."),
                accessibilityIdentifier: "libraryEmpty"
            )
        case .ready:
            readySections
            if model.isIndexing || model.isLoadingMore {
                DelayedProgressView(after: spinnerDelay)
                    .padding(.top, 24)
                    .accessibilityIdentifier("libraryIndexing")
            }
        }
    }
}

extension LibraryView {
    @ViewBuilder
    fileprivate func standardSection(_ section: LibrarySection) -> some View {
        SectionCaption(section.id.title, accessibilityIdentifier: "librarySection-\(section.id.rawValue)")
            .padding(.top, LibraryMetrics.sectionGap)
            .padding(.bottom, PalMetrics.captionToCardGap)
        GroupedCard(accessibilityIdentifier: "libraryCard-\(section.id.rawValue)") {
            ForEach(section.entries) { entry in
                LibraryRow(entry: entry, model: model)
            }
        }
    }

    @ViewBuilder
    fileprivate func macItem(_ item: MacLibraryItem) -> some View {
        switch item {
        case .header(let header):
            Text(header.title)
                .font(.ramp(iOS: .caption, mac: .subheadline))
                .foregroundStyle(PalTokens.textSecondary)
                .padding(.horizontal, 11)
                .padding(.top, 24)
                .padding(.bottom, 9)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("librarySection-\(header.id)")
        case .row(let row):
            MacLibraryRow(item: row, isPreparing: model.preparingEntryID == row.entry.id, model: model)
                .equatable()
        }
    }
}

private struct MacLibraryChips: View {
    let filters: [LibraryFilter]
    @Binding var selection: LibraryFilter

    var body: some View {
        HStack(spacing: 4) {
            ForEach(filters, id: \.self) { filter in
                let isSelected = selection == filter
                Button { selection = filter } label: {
                    Text(filter.title)
                        .font(.ramp(iOS: .caption, mac: .subheadline))
                        .foregroundStyle(isSelected ? PalTokens.inverseText : PalTokens.textSecondary)
                        .padding(.horizontal, 11)
                        .frame(height: 24)
                        .background(isSelected ? PalTokens.inverseFill : PalTokens.elevated, in: Capsule())
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(isSelected ? .isSelected : [])
                .accessibilityIdentifier("libraryFilter-\(filter.rawValue)")
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 6)
        .padding(.top, 14)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("libraryFilter")
    }
}

struct LibraryRow: View {
    let entry: LibraryEntry
    let model: LibraryModel

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if entry.isOpenable {
            Button { model.open(entry) } label: { rowContent }
                .buttonStyle(.plain)
                .accessibilityIdentifier("libraryRow-\(entry.id)")
                .accessibilityValue(Text(entry.kind.rawValue))
        } else {
            rowContent
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("libraryRow-\(entry.id)")
                .accessibilityValue(Text(entry.kind.rawValue))
        }
    }

    private var rowContent: some View {
        HStack(spacing: LibraryMetrics.iconToText) {
            LibraryIcon(entry: entry, model: model)
                .frame(width: LibraryMetrics.iconSize, height: LibraryMetrics.iconSize)
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(entry.title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(1)
                Text(entry.subtitle())
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textSecondary))
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if model.preparingEntryID == entry.id {
                ProgressView().controlSize(.small)
            }
        }
        .padding(.leading, LibraryMetrics.leadingInset)
        .padding(.trailing, PalMetrics.rowInset)
        .padding(.vertical, LibraryMetrics.rowVerticalPadding)
        .frame(minHeight: LibraryMetrics.rowHeight)
        .contentShape(Rectangle())
    }
}

struct LibraryIcon: View {
    let entry: LibraryEntry
    let model: LibraryModel
    var size = LibraryMetrics.iconSize
    var glyph: CGFloat = 20

    @Environment(\.hermesTheme) private var theme
    @Environment(\.faviconCache) private var faviconCache
    @Environment(\.displayScale) private var displayScale
    @State private var thumbnail: PlatformImage?

    var body: some View {
        switch entry.kind {
        case .link:
            linkIcon
        case .media:
            mediaIcon
        case .file:
            symbol("doc")
        }
    }

    @ViewBuilder
    private var linkIcon: some View {
        if let url = entry.url, let image = (faviconCache ?? .shared).image(for: url, pointSize: size, scale: displayScale) {
            Image(platformImage: image).interpolation(.none)
        } else {
            symbol("globe")
        }
    }

    @ViewBuilder
    private var mediaIcon: some View {
        if let thumbnail {
            Image(platformImage: thumbnail)
                .resizable()
                .scaledToFill()
                .frame(width: size, height: size)
                .clipShape(RoundedRectangle(cornerRadius: size * 0.22, style: .continuous))
        } else {
            symbol("photo")
                .task(id: entry.id) {
                    guard let data = await model.thumbnail(for: entry),
                          let image = await PlatformImage.thumbnail(from: data, side: 96)
                    else { return }
                    thumbnail = image
                }
        }
    }

    private func symbol(_ name: String) -> some View {
        PalIcon(name, ink: .secondary)
            .font(.system(size: glyph, weight: .light))
    }
}

private struct LibraryNotice: View {
    let title: String
    let message: String
    var actionTitle: String?
    var action: (() -> Void)?
    let accessibilityIdentifier: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(spacing: 8) {
            Text(title)
                .hermesText(.rowTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
            Text(message)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .multilineTextAlignment(.center)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .glassButtonStyle()
                    .accessibilityIdentifier("\(accessibilityIdentifier)-action")
                    .padding(.top, 8)
            }
        }
        .padding(.horizontal, 48)
        .padding(.top, 96)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}

enum LibraryMetrics {
    static let iconSize: CGFloat = 24
    static let leadingInset: CGFloat = 18
    static let iconToText: CGFloat = 10
    static let rowHeight: CGFloat = 65
    static let rowVerticalPadding: CGFloat = 12
    static let chipsToContent: CGFloat = 4
    static let sectionGap: CGFloat = 22
}
