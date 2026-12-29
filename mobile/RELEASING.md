# Releasing the Android app

Pushing to `main` releases automatically (`.github/workflows/mobile-release.yml`):

| What changed in `mobile/` | What happens | Reaches users |
|---|---|---|
| JavaScript / TypeScript only | `eas update` to the `production` channel | Downloaded on next app launch, applied on the launch after. No Play review. |
| Anything native: dependencies, `app.json`, config plugins, icons, `eas.json` | New EAS production build, auto-submitted to Google Play | After Play processes it (track: `submit.production.android.track` in `eas.json`, currently `internal`) |

The workflow decides exactly, using the app's **fingerprint** runtime version: if a
production build already exists for this commit's native fingerprint, JavaScript
ships over the air; otherwise a new store build is made. An update can therefore
never reach a binary that lacks the native code it needs.

A failed type-check (`npx tsc --noEmit`) stops the release.

You can also run it by hand: GitHub → Actions → *Mobile release (Android)* → *Run
workflow*, choosing `auto`, `update` (over-the-air only) or `build` (force a store build).

## One-time setup (repository secrets)

GitHub → Settings → Secrets and variables → Actions → *New repository secret*.

| Secret | Needed for | Value |
|---|---|---|
| `EXPO_TOKEN` | everything | expo.dev → Account settings → Access tokens (a robot/personal token for the `asphar0057` account) |
| `ANDROID_KEYSTORE_BASE64` | store builds | the upload keystore your current `credentials.json` points to, base64-encoded: `base64 -w0 path/to/release.jks` (PowerShell: `[Convert]::ToBase64String([IO.File]::ReadAllBytes("path\to\release.jks"))`) |
| `ANDROID_KEYSTORE_PASSWORD` | store builds | `keystorePassword` from your local `credentials.json` |
| `ANDROID_KEY_ALIAS` | store builds | `keyAlias` from your local `credentials.json` |
| `ANDROID_KEY_PASSWORD` | store builds | `keyPassword` from your local `credentials.json` |
| `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` | store builds | full JSON of a Google Cloud service account that has *Release* permission in Play Console (the file `eas.json` calls `google-play-key.json`) |

Use the **same keystore** that signed the builds already on Play; a different key is rejected.
Without `EXPO_TOKEN` the workflow is skipped with a warning instead of failing.

## Things to know

- **Version codes are stored on EAS** (`appVersionSource: "remote"`), so CI can auto-increment
  without committing. The first remote build starts from `android.versionCode` in `app.json`
  (4) and increments. Check with `npx eas-cli build:version:get -p android`.
- **The runtime policy changed from `appVersion` to `fingerprint`.** Builds already on Play use
  runtime `1.0.0`, so they will not receive new over-the-air updates. The first run after this
  change makes a new store build. Once users install it, JavaScript changes reach them over the air.
- **Publish over-the-air updates from CI only.** The fingerprint is computed on Linux in CI and
  on EAS. Publishing from a Windows machine can produce a different fingerprint (line endings)
  that no build matches.
- `EXPO_PUBLIC_*` values come from `build.production.env` in `eas.json`; the workflow injects them
  into over-the-air bundles too. Add new public variables there.
- Moving a release from `internal` to `production` is a one-click *Promote* in Play Console,
  or change `track` in `eas.json` to release straight to production.
