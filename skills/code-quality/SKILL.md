---
name: code-quality
description: "Use before naming target source files in a plan or sub-agent brief, before writing production code, and when reviewing or accepting code quality."
---

# Code Quality

Enforce internal software maintainability, modularity, and implementation reliability across all agent harnesses and projects through progressive on-demand context loading.

## Layer 1: Universal Engineering and Planning-Time Anti-Bloat Rules

### Planning and Sub-Agent Brief Gate

- Before naming target source files in any plan (`exit_plan_mode`, `.plans/`) or sub-agent / swarm brief, inspect the non-test line count and domain cohesion of every candidate file.
- When a candidate production source file already exceeds `600` non-test lines (hard ceiling: `1,000` non-test lines) or the change introduces a distinct domain responsibility, never write `Extend <oversized_file>` and never lock a parallel worker to a single oversized file.
- Place submodule extraction and module-tree wiring as Step 1 of the plan so execution models and parallel workers operate on cohesive, bounded submodules instead of appending to monoliths.
- Always propagate this skill and its matching language/platform reference paths in briefs for delegated implementation and code-quality review sub-agents, while excluding blind test-authoring sub-agents from implementation internals.

### Function Cohesion and Cognitive Complexity

- Keep every production function focused on a single level of abstraction with at most `150` non-test lines, cognitive complexity at most `25`, and at most `7` parameters.
- Group cohesive function parameters into dedicated domain input structs instead of extending long positional argument lists.
- Decompose top-level routers, dispatchers, and orchestrators into thin entry points (`< 150` lines) that enforce shared security/authorization guards up front and delegate to domain sub-handlers.

### Fail-Closed Error Handling

- Never use bare panic-on-error primitives on fallible runtime inputs, I/O, serialization, or synchronization locks in long-running daemons, libraries, or services.
- Propagate structured domain errors or recover explicitly so unexpected runtime states never crash background processes or silently swallow failures.

### Separable Test Architecture

- Place behavioral, contract, and multi-component integration tests in dedicated external test suites exercising public interfaces rather than accumulating multi-thousand-line private-state test blocks inside production source files.
- Keep production modules compilable and packageable cleanly when external test directories are stripped for independent distribution or private test repository separation.

## Four-Gate Code-Quality Acceptance Protocol

1. **Gate 1 — Deterministic Static Hygiene**: Verify zero formatter diffs, zero compiler and linter warnings (`-D warnings`), zero bare production panic primitives, and documented safety invariants on every unsafe block.
2. **Gate 2 — Modular Size and Complexity Bounds**: Verify zero production source files above the project ceiling (`1,000` non-test lines default) and zero oversized god-routers or god-functions.
3. **Gate 3 — Architectural Fitness Dry Run**: Run an executable fitness check verifying stack purity, absence of hardcoded developer or private LAN assumptions, unidirectional layer dependencies, and standalone buildability with external test suites removed.
4. **Gate 4 — Zero-Context Independent Architecture and Maintainability Audit**: Run a fresh zero-history high-reasoning read-only review checking DRY adherence, absence of swallowed errors, lock-granularity safety, and naming/documentation alignment until zero Critical and zero High structural defects remain.

## Progressive Context Routing Table (Conditional On-Demand Loading)

Inspect the languages and target platforms touched by the current task and open **only** the matching reference files below with `read_file`; never load unrelated language or platform references into context.

| Condition on Touched Files or Target Platform | Reference to Load |
| :--- | :--- |
| Touching `.rs` files or `Cargo.toml` manifests | `references/lang/rust.md` |
| Touching `.swift` files, `.xcodeproj`, or `Package.swift` | `references/lang/swift.md` |
| Touching Apple platform GUI targets (macOS, iOS, iPadOS, tvOS, Mac Catalyst, visionOS, watchOS, WidgetKit) | `references/platform/apple-gui.md` |

## Forensic Bloat Attribution Tool

- Whenever oversized files or repeated append-only edits appear in a repository, run `scripts/trace_transcript_bloat.py` to trace git growth curves and conversation transcripts back to upstream plans, swarm briefs, and model edits.
