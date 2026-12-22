import PalDesign
import SwiftUI

struct TimeZoneClockSummary: View {
    enum Style {
        case hero
        case row
    }

    let identifier: String
    let style: Style

    @ScaledMetric(relativeTo: .title) private var heroFace: CGFloat = 72
    @ScaledMetric(relativeTo: .headline) private var rowFace: CGFloat = 54

    private var zone: TimeZone { TimeZone(identifier: identifier) ?? .current }
    private var face: CGFloat { style == .hero ? heroFace : rowFace }

    var body: some View {
        TimelineView(.everyMinute) { context in
            HStack(spacing: 14) {
                TimeZoneClockFace(date: context.date, zone: zone)
                    .frame(width: face, height: face)
                VStack(alignment: .leading, spacing: 2) {
                    Text(Self.timeText(at: context.date, in: zone))
                        .font(.ramp(iOS: style == .hero ? .title2 : .headline, mac: .headline, weight: .semibold))
                        .foregroundStyle(PalTokens.textPrimary)
                    Text("\(TimeZoneNames.display(identifier)), \(Self.offsetText(at: context.date, in: zone))")
                        .font(style == .hero ? .subheadline : .footnote)
                        .foregroundStyle(PalTokens.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("timeZoneClock")
        }
    }

    private static func timeText(at date: Date, in zone: TimeZone) -> String {
        date.formatted(Date.FormatStyle(date: .omitted, time: .shortened, timeZone: zone))
    }

    private static func offsetText(at date: Date, in zone: TimeZone) -> String {
        date.formatted(Date.FormatStyle(timeZone: zone).timeZone(.localizedGMT(.short)))
    }
}

struct TimeZoneClockFace: View {
    let date: Date
    let zone: TimeZone

    private var angles: (hour: Angle, minute: Angle) {
        var calendar = Calendar.current
        calendar.timeZone = zone
        let parts = calendar.dateComponents([.hour, .minute], from: date)
        let minute = Double(parts.minute ?? 0)
        let hour = Double((parts.hour ?? 0) % 12) + minute / 60
        return (.degrees(hour * 30), .degrees(minute * 6))
    }

    var body: some View {
        let angles = angles
        ZStack {
            Circle().fill(PalTokens.elevated)
            Circle().strokeBorder(PalTokens.borderStrong, lineWidth: 2)
            ClockHand(length: 0.5, angle: angles.hour)
                .stroke(PalTokens.textPrimary, style: StrokeStyle(lineWidth: 3, lineCap: .round))
            ClockHand(length: 0.72, angle: angles.minute)
                .stroke(PalTone.warning.solid, style: StrokeStyle(lineWidth: 2, lineCap: .round))
            Circle().fill(PalTokens.textPrimary).frame(width: 6, height: 6)
        }
        .accessibilityHidden(true)
    }
}

private struct ClockHand: Shape {
    let length: CGFloat
    let angle: Angle

    func path(in rect: CGRect) -> Path {
        let center = CGPoint(x: rect.midX, y: rect.midY)
        let reach = min(rect.width, rect.height) / 2 * length
        var path = Path()
        path.move(to: center)
        path.addLine(to: CGPoint(x: center.x + reach * sin(angle.radians), y: center.y - reach * cos(angle.radians)))
        return path
    }
}
