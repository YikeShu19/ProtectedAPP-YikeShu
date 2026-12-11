# ProtectedAPP YikeShu中英文版密码锁

A native iOS in-app passcode lock, derived from [tien0246/ProtectedApp](https://github.com/tien0246/ProtectedApp).

## Current development line

This repository is the independent continuation of the native rewrite. The maintained source and build configuration are kept in `rebuild/`; the earlier prototype and its automatic build workflow are not part of this repository.

The rewrite keeps the original four-digit passcode flow and timeout settings while replacing the single-window lifecycle with per-\`UIWindowScene\` sessions.

## Liquid Glass implementation

- **iOS 26 and later:** uses UIKit's public \`UIGlassEffect\` for interactive keypad buttons.
- **iOS 14–25:** uses \`UIVisualEffectView\` with system material, plus Core Animation gradients, edge highlights, and spring-based press feedback.
- The layout uses Auto Layout and safe-area constraints rather than fixed screen dimensions.

The visual and interaction research references are [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass) and [0kzh/glisse](https://github.com/0kzh/glisse). Both are web/React projects. Their WebGL renderers, shaders, and React source are not copied into this native implementation.

## Features retained

- Four-digit passcode, with the original default value \`0000\`.
- Lock screen on first use in each scene.
- Privacy cover while a scene is inactive.
- Configurable background timeout (default: 15 seconds).
- Lockout after five failed attempts, with an exponentially increasing delay.
- Three-finger double-tap gesture for passcode and timeout settings.
- Separate lock windows and input buffers for connected scenes.

## Build

The Theos project is in \`rebuild/\`. Its workflow is \`.github/workflows/rebuild.yml\`.

**The rebuild workflow is manual-only.** It has no push or pull-request trigger. A build must be explicitly approved by the repository owner before it is started.

The configured build produces separate \`arm64\` and \`arm64e\` dynamic libraries. A successful build will not, by itself, prove runtime compatibility with every app, injector, LiveContainer guest, or iOS release.

## Loading and testing

The intended loading paths are TrollStore-based injection (for example, through a compatible injector) and LiveContainer's per-app tweak loading. These paths still require separate on-device validation.

Test with a non-sensitive app first. Verify cold launch, correct and incorrect passcodes, timeout behavior, lockout recovery, scene changes, orientation changes, and app switching.

## Security limitations

The passcode is stored as a plain string in \`NSUserDefaults\`, retaining the upstream storage model. It is not encrypted credential storage and is not Keychain-grade protection. Do not reuse an important password or treat this module as a high-assurance security boundary.

The module also cannot protect an app if the dylib is not loaded or its window hook is not installed. Runtime behavior must be verified on the actual target app and loading method.

Window interception has additional compatibility limits:

- The hooks are scoped to `UIWindow`; they do not replace `UIView`'s inherited `setHidden:` implementation.
- A custom `UIWindow` subclass that completely overrides `makeKeyAndVisible` or `setHidden:` without calling `super` can bypass the base-class hooks. Visibility notifications and scene-window reconciliation are fallback discovery paths, not a guarantee against a brief exposure.
- Other injected tweaks may also exchange or replace these Objective-C methods. Conventional chained swizzling can coexist, but a plugin that overwrites an implementation without preserving the previous implementation can break interception. This cannot be resolved universally by another swizzle.

## Attribution

- Original project: [tien0246/ProtectedApp](https://github.com/tien0246/ProtectedApp)
- Original author: tien0246
- Original license: MIT; see [LICENSE](./LICENSE)
- Design research references: [Liquid Glass UI](https://github.com/bilalgursen/liquid-glass) and [Glisse](https://github.com/0kzh/glisse)
- See [NOTICE.md](./NOTICE.md) for details.
