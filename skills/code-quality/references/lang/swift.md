# Swift Code Quality Reference

Load this reference only when planning, writing, or reviewing Swift (`.swift`, `.xcodeproj`, or `Package.swift`) targets.

## Safety and Compiler Hygiene

- Prohibit `try!` and `as!` force-unwrapping and force-casting in production code; propagate typed `Error` values or handle optional bindings explicitly.
- Require zero Swift compiler warnings in Debug and Release `xcodebuild` or `swift build` invocations across project source files.
- Enforce explicit Swift 6 concurrency and actor-isolation annotations (`MainActor`, `Sendable`, `nonisolated`) rather than suppressing isolation diagnostics with unsafe global state.

## Modularity and View-Controller Cohesion

- Keep view controllers, models, and transport clients separated by domain responsibility so no single Swift source file absorbs unrelated screens or network layers.
- Isolate Keychain, filesystem, and helper-process tests to ephemeral test directories and isolated keychains so automated test runs never touch operator user state.
