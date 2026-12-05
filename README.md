# WeZZard Secretary

Personal author-identity and X-audience Agent Skills for WeZZard, packaged under the [Agent Skills](https://agentskills.io/specification) specification and installable via [npx skills](https://github.com/vercel-labs/skills).

> Reusable engineering, code-quality, gate-hooks, security-audit, discovery, and communication skills (including `/communicate`) live in [WeZZard/agent-kit](https://github.com/WeZZard/agent-kit).

## Skills

### Model-Invoked Skills

The agent loads these skills on its own when the task matches the description.

#### bridge-on-x

Write a post. Use when bringing a subject from one community into another so newcomers read it through and care, for example introducing a developer project to designers or investors. Not for amplifying, reposting or announcing.

Carries a subject from one community into another with a hook, a plain how-it-works, and an emotional push in the author's own voice, drawing audience context from `/get-mood-on-x` and communication discipline from `/communicate` (provided by [WeZZard/agent-kit](https://github.com/WeZZard/agent-kit)).

#### get-mood-on-x

Use before writing anything for an X account, and whenever that read may have changed: get a fresh read on who the author is, whom the author speaks for, and who the audience is right now, then hand a short brief to the writing skill, such as `bridge-on-x`.

Each run fetches new followers, bios, and original posts on X, adds them to a local SQLite file, and reads the whole file before writing an audience brief of at most 120 words.

## Installation

### Multi-Harness Convergence with `WeZZard/agent-kit`

Converge both the shared public suite and these personal skills into `~/.agents/skills/` and maintain uniform per-skill symlinks across Antigravity, Claude Code, Pi, OpenCode, and Codex:

```bash
python3 ../agent-kit/skills/gate-hooks/scripts/sync_harness_skills.py \
  --source-repo ../agent-kit \
  --source-repo .
```

### Installing via `npx skills`

```bash
npx skills add WeZZard/secretary -g -a pi \
  --skill bridge-on-x --skill get-mood-on-x

# Verify with:
npx skills list -g

# Update after a change in this repo:
npx skills update bridge-on-x get-mood-on-x
```

## Package Structure

```text
skills/
├── bridge-on-x/
│   └── SKILL.md
└── get-mood-on-x/
    └── SKILL.md
```

## License

MIT — see [LICENSE](LICENSE).
