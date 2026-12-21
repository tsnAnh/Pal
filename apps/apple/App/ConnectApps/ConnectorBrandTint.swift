import PalConnect
import SwiftUI

enum ConnectorBrandTint {
    private static let hex: [String: UInt32] = [
        "airtable": 0x18BFFF, "atlassian": 0x2684FF, "aws-knowledge": 0xFF9900, "buildkite": 0x14CC80, "calendly": 0x006BFF,
        "canva": 0x00C4CC, "circleci": 0x8A8A8A, "clickhouse": 0xE6E600, "clickup": 0x7B68EE, "cloudflare": 0xF38020,
        "cloudinary": 0x3448C5, "comfy-cloud": 0xFFD21E, "context7": 0x8A8A8A, "datadog": 0x632CA6, "discord": 0x5865F2,
        "dropbox": 0x0061FF, "figma": 0xF24E1E, "gamma": 0x8A8A8A, "github": 0x8A8A8A, "gitlab": 0xFC6D26,
        "google-ads": 0x4285F4, "google-workspace": 0x4285F4, "grafana": 0xF46800, "higgsfield": 0x8A8A8A,
        "hugging_face": 0xFFD21E, "intercom": 0x1F8DED, "linear": 0x5E6AD2, "microsoft-learn": 0x0078D4,
        "mintlify": 0x0D9373, "miro": 0xFFD02F, "monday": 0xFF3D57, "neon": 0x00E599, "netlify": 0x32E6E2,
        "notion": 0x8A8A8A, "paypal": 0x003087, "posthog": 0xF9BD2B, "postman": 0xFF6C37, "prisma-postgres": 0x5A67D8,
        "railway": 0xA78BFA, "resend": 0x8A8A8A, "semgrep": 0x00A99D, "sentry": 0x8D6CF0, "shopify": 0x7AB55C,
        "slack": 0x4A154B, "stripe": 0x635BFF, "supabase": 0x3FCF8E, "t3code": 0x8A8A8A, "todoist": 0xE44332,
        "trello": 0x0052CC, "twilio-docs": 0xF22F46, "unreal-engine": 0x8A8A8A, "upwork": 0x14A800, "vercel": 0x8A8A8A,
        "webflow": 0x146EF5, "wolfram": 0xDD1100, "wordpress-com": 0x21759B,
    ]

    static func color(for app: ConnectApp) -> Color? {
        guard case .logo(let id) = app.tileMark, let value = hex[id] else { return nil }
        return Color(
            red: Double((value >> 16) & 0xFF) / 255, green: Double((value >> 8) & 0xFF) / 255, blue: Double(value & 0xFF) / 255
        )
    }
}
