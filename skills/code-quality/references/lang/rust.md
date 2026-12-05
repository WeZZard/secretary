# Rust Code Quality Reference

Load this reference only when planning, writing, or reviewing Rust (`.rs` / `Cargo.toml`) targets.

## Static Hygiene and Compiler Enforcement

- Enforce standard formatting with `cargo fmt --all -- --check` producing zero diffs across the workspace.
- Enforce strict static analysis with `cargo clippy --workspace --all-targets -- -D warnings` producing zero warnings.
- Enable `#![cfg_attr(not(test), deny(clippy::unwrap_used))]` and `#![deny(clippy::undocumented_unsafe_blocks)]` in every library and binary crate root.
- Document every `unsafe { ... }` block with an immediately preceding `// SAFETY:` comment proving pointer validity, ownership rules, lifetime bounds, or async-signal safety.
- Handle `std::sync::Mutex` and `std::sync::RwLock` poisoning explicitly via `.unwrap_or_else(|e| e.into_inner())` or structured `Result` errors inside a shared internal lock helper rather than calling `.unwrap()`.
- Preserve exact IEEE-754 mathematical reference constant tables (such as Lanczos, Chebyshev, or Gauss-Legendre coefficients) with targeted `#[allow(clippy::excessive_precision)]` and an explanatory comment rather than truncating digits.
- Preserve existing public inherent `from_str` method signatures when maintaining API compatibility by annotating them with targeted `#[allow(clippy::should_implement_trait)]` rather than breaking external callers.

## Defeating God-Struct Private-Field Gravity

- Convert any growing single-file struct or store module (`> 600` non-test lines) into a directory module (`<module>/mod.rs` plus `<module>/<domain>.rs` submodules) before adding new domain methods.
- Keep internal state fields such as database connections or shared maps scoped to `pub(super)` inside `<module>/mod.rs` so cohesive domain submodules can split `impl <Struct>` blocks cleanly without leaking private state to external callers.
- Re-export all public types and entry points from `<module>/mod.rs` (`pub use`) so downstream crates and external tests keep identical import paths.
- Relocate contract and behavioral test suites out of production `src/` files into `crates/<crate>/tests/` so production modules stay uncluttered and external test suites remain cleanly separable.
