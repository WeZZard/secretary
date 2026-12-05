# Apple GUI Platform Quality Reference

Load this reference only when planning, writing, or reviewing Apple platform GUI targets (macOS, iOS, iPadOS, tvOS, Mac Catalyst, visionOS, watchOS, or WidgetKit).

## UI Framework Policy

- Prohibit `SwiftUI` on every target platform that supports AppKit or UIKit.
- Use **AppKit** (`import AppKit`) for all macOS targets.
- Use **UIKit** (`import UIKit`) for iOS, iPadOS, tvOS, Mac Catalyst, and visionOS 2D/windowed targets.
- Never `import SwiftUI` or use SwiftUI bridging or hosting APIs (`NSHostingView`, `NSHostingController`, `UIHostingController`, `UIHostingConfiguration`, or SwiftUI `#Preview` macros) inside AppKit, UIKit, or shared modules.
- Allow `SwiftUI` **only** in dedicated targets whose platform or system extension point exclusively provides SwiftUI with no AppKit or UIKit equivalent (such as watchOS app UI, WidgetKit extensions, or visionOS `ImmersiveSpace` / volumetric scene entry points), strictly isolated so `import SwiftUI` never leaks into shared modules or AppKit/UIKit targets.

## Programmatic UI Conventions

- Construct all windows, menus, view controllers, views, and Auto Layout constraints programmatically in Swift.
- Do not add `.storyboard` or `.xib` interface builder files.
- Keep `ENABLE_PREVIEWS` disabled or omitted from Xcode build settings.
- Use explicit programmatic entry points and lifecycles: `@main` configuring `NSApplication.shared` and retaining `NSApplicationDelegate` on macOS AppKit, and explicit `UIApplicationDelegate` + `UISceneDelegate` hierarchies on UIKit platforms.
