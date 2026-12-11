# Multi-Scene Architecture and Validation Notes

## Status

The current source contains a per-`UIWindowScene` session design. Each connected scene owns its lock window, keypad input buffer, activation state, and background timestamp. Passcode, failed-attempt count, timeout preference, and lockout deadline remain app-wide.

This is an implementation candidate, not a runtime-validated security product. Static checks and successful compilation cannot prove UIKit lifecycle behavior across all apps, loaders, or iOS versions.

## State ownership

### App-wide state

The coordinator owns:

- The passcode and its current persistence format.
- Failed-attempt count and lockout deadline.
- Timeout preference.
- Shared lockout state.

These values must not be copied into independent scene sessions. Current UI authentication and settings actions are expected to run on the main queue. Any future background caller that changes shared security state must be serialized through one coordinator or queue.

### Scene-specific state

Each connected scene owns:

- Its own lock/privacy window and presentation controller.
- Its own entered-code buffer.
- Its own lock-screen presentation and activation state.
- Its own background timestamp.
- Its own pending alert/retry generations and deferred-window collection.

A scene must never reuse another scene's input buffer or presentation window. Disconnecting a scene must release its presentation state without clearing app-wide passcode or lockout state.

## Lifecycle model

The implementation observes scene connection, activation, deactivation, background, and disconnection events.

Expected behavior:

1. Scene deactivation records that scene's transition time, clears partial input, and establishes a privacy cover.
2. Scene activation evaluates that scene's timeout and lock state.
3. An app-wide lockout requires every active scene to remain covered.
4. A scene that disconnects invalidates its pending callbacks, retires its overlay, and leaves the scene registry.
5. The module's own overlay window must be excluded from the protected-app window hook.
6. UIApplication-wide lifecycle notifications must not duplicate timeout accounting while scene sessions are connected.
7. A newly created app window must not bypass the protection gate or cause duplicate initial lock presentation.

## Protection-cover checks

The window gate validates more than the presence of a non-null overlay. It checks the current overlay identity, retirement marker, scene association, window level, root view attachment, privacy-cover attachment, visibility, opacity, and cover geometry.

Deferred app windows are held until the cover is ready. Retry work is generation-bound and bounded so stale callbacks cannot release windows after a scene has been replaced or disconnected.

These checks are intended to prevent a damaged, stale, transparent, or wrong-scene overlay from being treated as a valid privacy cover. They are source-level invariants, not proof that UIKit has composited the cover before every protected frame.

## Important failure boundary

The overall module is **not fail-closed in every failure mode**:

- If the dylib is not loaded, no hook can protect the app.
- If UIKit prerequisites are unavailable or hook installation is refused, the protected app can continue without this overlay.
- If overlay creation or presentation fails before a valid cover is established, the current startup path does not provide a universal guarantee that protected content remains hidden.
- A successful CI build does not prove that the injection loader selected the intended process or guest.

Do not describe this module as a guaranteed privacy barrier or as protection against a hostile process owner, another injected module, or loader failure. A future stronger startup policy must define recovery from a missing cover without creating an unbounded blank screen or allowing a later window to bypass protection.

## Storage and security

The current passcode is stored as a plain string in `NSUserDefaults`. This is not encrypted credential storage and is not Keychain-grade protection.

The storage namespace depends on the host environment. TrollFools uses the injected target app's defaults. LiveContainer may redirect guest defaults into a guest-specific namespace, but the exact behavior—including duplicated guests with the same bundle identifier—must be verified on device. Host-provided namespacing is not encryption and is not a security boundary supplied by this module.

Do not reuse an important password. Do not rely on this tweak as the sole protection for sensitive data.

## Runtime validation matrix

Before claiming compatibility, test separately under TrollFools injection and LiveContainer's per-guest tweak loading.

- **Single-scene app:** cold launch, warm launch, short background, expired timeout, correct/incorrect passcode, lockout, and recovery.
- **Legacy window app:** missing/invalid cover recovery and legacy key-window readiness.
- **Multiple scenes:** lock two scenes, enter digits in alternating order, unlock one, and confirm the other remains covered.
- **Scene lifecycle:** deactivate/reactivate one scene while another remains active; disconnect and reconnect a scene.
- **Window creation:** create additional app windows after unlock and confirm no duplicate lock screen or protection bypass.
- **Layout:** portrait, landscape, iPad Split View, Stage Manager, compact LiveContainer windows, and safe-area changes.
- **Modal interactions:** settings alerts, lockout alerts, permission prompts, and system authentication sheets.
- **Stale callbacks:** disconnect/deactivate a scene while keypad, alert, or delayed authentication callbacks are pending.
- **Shared lockout:** trigger lockout from one scene and verify all scene input buffers are cleared and all active scenes remain covered.
- **Persistence:** malformed defaults, invalid passcode data, timeout boundaries, and persistence failure.
- **Hook installation:** confirm the dylib loads, the hook installs once, the module's own window does not recurse, and duplicate injection does not exchange the selector twice.

A passing source test and CI build are necessary checks, not substitutes for this matrix.

## CI scope

The repository's static regression script checks selected source-ordering, scene ownership, cover-readiness, retry, and stale-callback invariants. The Actions workflow builds separate `arm64` and `arm64e` dylibs and checks architecture slices and direct dependencies on common jailbreak injection runtimes.

A green run means only that the configured source checks and build steps passed for that commit. It does not certify runtime compatibility or security.
