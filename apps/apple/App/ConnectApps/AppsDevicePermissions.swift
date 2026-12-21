import PalConnect
import PalDesign
import PalDevice
import PalProtocol
import SwiftUI

struct AppsPermissionItem: View {
    let row: DeviceConnectorRow
    @Bindable var devices: DeviceConnectorsModel

    private var identifier: String { "deviceConnector-\(row.id.rawValue)" }

    var body: some View {
        HStack(spacing: 9) {
            DeviceTile(connector: row.id, size: AppsMetrics.permissionLogo, radius: AppsMetrics.permissionLogo * 0.27)
            Text(row.entry.title)
                .font(AppsMetrics.pillFont)
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
            AppsPermissionAction(row: row, devices: devices, compact: true)
        }
        .padding(.leading, 10)
        .padding(.trailing, 9)
        .frame(height: AppsMetrics.permissionHeight)
        .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: AppsMetrics.permissionRadius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: AppsMetrics.permissionRadius, style: .continuous).strokeBorder(PalTokens.divider, lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

struct AppsPermissionAction: View {
    let row: DeviceConnectorRow
    @Bindable var devices: DeviceConnectorsModel
    var compact = false

    private var identifier: String { "deviceConnector-\(row.id.rawValue)-action" }

    var body: some View {
        if devices.busy.contains(row.id) {
            ProgressView().controlSize(.small)
        } else {
            switch DeviceRowPresentation(row: row).action {
            case .allow:
                Button(String(localized: "Allow")) { Task { await devices.allow(row.id) } }
                    .glassButtonStyle()
                    .accessibilityIdentifier(identifier)
            case .openSettings:
                Button(String(localized: "Open settings")) { devices.openSettings(for: row.id) }
                    .glassButtonStyle()
                    .accessibilityIdentifier(identifier)
            case nil:
                if row.state == .allowed { allowedMark }
            }
        }
    }

    @ViewBuilder
    private var allowedMark: some View {
        if compact {
            PalIcon("checkmark", ink: .success)
                .font(.footnote.weight(.bold))
                .accessibilityLabel(Text("Allowed"))
        } else {
            ConnectConnectedMark(title: String(localized: "Allowed"))
        }
    }
}

struct AppsPermissionStrip: View {
    let section: DeviceSection
    @Bindable var devices: DeviceConnectorsModel
    let showAll: () -> Void

    private var items: [DeviceConnectorRow] {
        let shown = section.rows.filter { $0.state != .unavailable }
        return shown.filter { $0.state != .allowed } + shown.filter { $0.state == .allowed }
    }

    var body: some View {
        VStack(spacing: 0) {
            AppsBlockTitle(title: section.title, identifier: "connectAppsSection-device-this-device") {
                AppsTextAction(title: String(localized: "See all \(section.rows.count)"), identifier: "appsPermissionsSeeAll", action: showAll)
            }
            ScrollView(.horizontal) {
                HStack(spacing: 8) {
                    ForEach(items) { row in AppsPermissionItem(row: row, devices: devices) }
                }
                .padding(.vertical, 1)
            }
            .contentMargins(.horizontal, AppsMetrics.margin, for: .scrollContent)
            .scrollIndicators(.hidden)
            .palHorizontalEdgeFade()
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("appsPermissions")
    }
}

struct AppsPermissionStripSkeleton: View {
    let title: String

    var body: some View {
        VStack(spacing: 0) {
            AppsBlockTitle(title: title, identifier: "connectAppsSection-device-this-device")
            HStack(spacing: 8) {
                ForEach(0..<4, id: \.self) { _ in
                    HStack(spacing: 9) {
                        AppsSkeletonShape(width: AppsMetrics.permissionLogo, height: AppsMetrics.permissionLogo, radius: 7)
                        AppsSkeletonShape(width: 60)
                    }
                    .padding(.horizontal, 10)
                    .frame(width: 150, height: AppsMetrics.permissionHeight, alignment: .leading)
                    .background(PalTokens.elevated.opacity(0.6), in: RoundedRectangle(cornerRadius: AppsMetrics.permissionRadius, style: .continuous))
                }
            }
            .padding(.horizontal, AppsMetrics.margin)
            .frame(maxWidth: .infinity, alignment: .leading)
            .clipped()
        }
        .accessibilityHidden(true)
        .accessibilityIdentifier("appsPermissionsLoading")
    }
}

struct AppsDeviceList: View {
    let section: DeviceSection
    @Bindable var devices: DeviceConnectorsModel

    private var allowed: Int { section.rows.filter { $0.state == .allowed }.count }

    var body: some View {
        VStack(spacing: 0) {
            AppsBlockTitle(title: section.title, identifier: "connectAppsSection-device-this-device") {
                Text("\(allowed) of \(section.rows.count) allowed")
                    .font(AppsMetrics.sideFont)
                    .foregroundStyle(PalTokens.textTertiary)
            }
            AppsListCard {
                ConnectRows(section.rows) { row in
                    let look = DeviceRowPresentation(row: row)
                    ConnectRow(
                        title: row.entry.title, subtitle: look.summary, identifier: "deviceConnector-\(row.id.rawValue)",
                        icon: { DeviceTile(connector: row.id) },
                        trailing: { AppsPermissionAction(row: row, devices: devices) }
                    )
                }
            }
        }
    }
}
