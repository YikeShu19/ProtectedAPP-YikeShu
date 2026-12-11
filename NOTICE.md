# Third-party notices

## ProtectedApp

The application-lock behavior in this repository is derived from:

- Project: [tien0246/ProtectedApp](https://github.com/tien0246/ProtectedApp)
- Original author: tien0246
- License: MIT
- Original source file: \`Tweak.xm\`

The original MIT license and copyright notice are retained in the repository's \`LICENSE\` file. The native rewrite in \`rebuild/\` is a modified derivative and is not an official upstream release.

## Liquid Glass design research

The following MIT-licensed projects were studied as visual and technical references:

- [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass) — React components using a shared WebGL2 glass renderer.
- [0kzh/glisse](https://github.com/0kzh/glisse) — web implementation using glass refraction, WebGL rendering, and browser fallbacks.

No React components, WebGL renderer code, or shader source from these projects has been copied into \`rebuild/\`. The native interface uses UIKit's public glass and visual-effect APIs, together with Core Animation.

## Apple frameworks

The native implementation uses public APIs from UIKit, Foundation, and QuartzCore. UIKit's \`UIGlassEffect\` is used when available on iOS 26 and later; earlier supported systems use \`UIVisualEffectView\` and Core Animation styling.
