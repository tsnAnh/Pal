# Connect to a gateway

A signed-out user sees the Pal landing, connects to their Hermes gateway through the system web authentication sheet, and lands on the bot roster; Settings shows the signed-in account.

## Sub-features

`connect-signin`, `connect-account`, `connect-signout`, `connect-add-account`, `connect-error`, `connect-restore`.

## How to get to it (user POV)

Open the app signed out, choose other options, enter the gateway address and sign in.

## Driving it with verify-ios

Drive `SignInFlowTests` and the Settings account tests in `SettingsE2ETests`. Proof: run.mov and shots/, with gateway.log showing the login and app-os-log.txt the app's auth events. No shipped test types a bad address, so `connect-error` stays unverified until one is added.

## Gotchas

- `signInIfNeeded` returns early when the roster already exists; a test that must prove sign-in launches with `-hermes-reset-credentials`.
- The consent alert belongs to SpringBoard; query it through `XCUIApplication(bundleIdentifier:)`.
- The password field may need the keyboard `Done` dismissed before Sign in is hittable.
- The app connects to `HERMES_UITEST_BASE_URL`; a different base URL is a different test.
- The xcresult contains the typed sandbox password: valid only for the sandbox gateway; redact before sharing.
