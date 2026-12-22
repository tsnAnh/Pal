# Pal (apps/apple)

Pal is one SwiftUI target (`supportedDestinations: [iOS, macOS]` in `project.yml`) that ships the iPhone and the Mac app. Read `.agents/skills/verify-ios/SKILL.md` before running UI tests.

## Rule 0: every change ships on iPhone and Mac

A feature, fix or UI change in `apps/apple` lands for both platforms in the same change: the shared code, the iPhone surface and the Mac surface (`App/Mac/`). Build both destinations before calling it done (`xcodebuild -scheme Pal -destination 'generic/platform=iOS Simulator'` and `-destination 'platform=macOS'`). A change that is truly one-platform (a Mac menu command, an iPhone-only gesture) says so and why in the PR body.

## Rule 1: service suggestions follow Connected apps

A Suggested item that depends on a service shows only when Connected apps reports that service connected. Otherwise, unknown state included, it is hidden with no placeholder. An empty Suggested section does not render. Slack is not a suggestion: the bot profile always shows its Slack row (`ProfileSlackStatus`, `BotProfileModel.loadSlack`), since Slack is about the bot, not a connected app.

## Rule 2: credentials are set in the app

- Secrets: the app never receives a token. Keys go from the masked field straight to the gateway (`auth.submit_credential` or the connector's authenticated settings call), never echoed, logged, stored or held in a plain `String` past the field (`SecretString` redacts).
- Any configuration or credential the apps need (Slack and Telegram included) is settable from the Swift apps (`SecretEntryView`, `SecretField` or a settings form), never only via terminal, SSH or the hermes CLI.

## Rule 3: UI changes start from an owner-approved HTML mockup

Any unit that adds or changes what a person sees in the Pal app (macOS, iPhone, iPad, desktop: a screen, card, control, spacing, colour, empty or error state) is two steps, follow-up polish on a shipped screen included.

- Step 1, mockup: one self-contained HTML file of the result, with the app's real tokens, fonts, colours and spacing, light and dark, Mac and iPhone sizes where both apply, and every state (normal, empty, error, loading, long text). Hand it to the owner to open.
- Step 2, code: only after the owner approves the mockup in his own words. It is the spec; any deviation goes in the PR body as "Deviation:" with the reason.
- The project bot makes the mockup with its own tools and shares it in chat. Do not start a Faker Kit coding session to make a mockup. Start the implementation session only after approval and include the approved mockup in its brief. If a session receives a UI task without it, report the missing approval and stop without edits or a pull request.
- Exempt: changes with no visible effect (logic, gateway, data, CI); the brief says so.

## Learned

- Pal builds: pull main first; Mac UI tests: real Keychain, serial, fake creds; update: xcodegen, Release→/Applications, devicectl, Scripts/testflight; Mac release: tag mac-v*
- Mac/iOS parity+shared code (`check --only swift-platform-parity`, gaps in `.platform-parity.json`); confirms/alerts = system `.alert` on both, never custom in-window dialogs; Mac small buttons = native push, not glass; no streamed text (avatar+step+dots); Liquid Glass ToolbarItems; pinned bots top; no other brands; bot Qs never expire; NO_REPLY-type markers never shown/flashed anywhere; motion: iPhone=.zoom from source (never into multi-detent sheet), no bounce, Settings plain sheet, message long-press=system contextMenu lift; Mac no zoom/hero, timings in MacMotion
- Avatars: 15 blobs (heart = primary bot, 🩷 #E05CAC), 1:1:1 3D, unlit; black eyes (white→gray in light); body turns to pointer with eyes (no eyes-only/1-eye anims), upright on hover; rest eyes up-right, slanted; review render pre-build
- iPhone screenshot (device): `pymobiledevice3 developer dvt screenshot <out.png>`
- Push: Pi APNs key DDRHGPZC24 sandbox-only, topic dev.tsnanh.pal (key limit hit); TF/App Store need a prod key; env from signature (`SignedPushEnvironment`); gateway: `hermes pm install --extra apns`
- swift-lint baseline (`.swiftlint-baseline.json`) matches messages incl. counts: growing an oversized file/type/func re-fails it, shrinking passes; offset lines, never re-baseline
