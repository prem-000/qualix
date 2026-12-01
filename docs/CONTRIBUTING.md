# Contributing to Quality Assurance Guardian

Thank you for helping build QAG. This guide explains how to propose changes, set up your environment, and get work merged.

Read the [README](README.md) first, then the doc for the area you are changing:
[Architecture](docs/ARCHITECTURE.md) · [Backend](docs/BACKEND.md) · [Extension](docs/EXTENSION.md) · [Website](docs/WEBSITE.md) · [Agents](docs/AGENTS.md) · [Integrations](docs/INTEGRATIONS.md) · [Events](docs/EVENTS.md) · [Security](docs/SECURITY.md) · [Plan](docs/PLAN.md)

---

## 1. Ground Rules

1. **One source of truth.** The backend and Project State Manager own plans and completion. Do not add competing plans or completion logic to the extension or website.
2. **Evidence over claims.** Do not mark work complete without verification evidence.
3. **No unsupported assumptions.** Do not depend on private IDE chats or undocumented agent internals.
4. **Security first.** Follow [SECURITY.md](docs/SECURITY.md). Never commit secrets.
5. **Honest claims.** Do not describe a feature as unique without a documented comparison.
6. **Stay in scope.** Check the [MVP scope](docs/PLAN.md#4-mvp-scope) before starting large new work.

## 2. Ways to Contribute

- Report bugs and request features.
- Improve documentation.
- Research and validation notes (see the Phase 1 items in [PLAN.md](docs/PLAN.md)).
- Code: extension, backend, website, agents, integrations.
- Tests and tooling.

## 3. Getting Started

### Prerequisites (proposed)

| Tool | Purpose |
|---|---|
| Node.js (LTS) and a package manager | Website and extension |
| Python 3.11+ | Backend |
| Docker | Sandbox and local services |
| PostgreSQL (via Docker) | Project state |
| VS Code | Extension development |
| Git | Version control |

> Pin exact versions in the repo (for example `.nvmrc`, `pyproject.toml`) once the scaffold exists.

### Setup

```bash
git clone <repository-url>
cd quality-assurance-guardian
cp .env.example .env     # fill in local values; never commit .env
```

Then follow the area-specific setup:

- Backend: [docs/BACKEND.md](docs/BACKEND.md#11-local-development)
- Extension: [docs/EXTENSION.md](docs/EXTENSION.md#11-local-development)
- Website: [docs/WEBSITE.md](docs/WEBSITE.md#6-local-development)

## 4. Workflow

1. **Find or open an issue.** Describe the problem, area, and phase.
2. **Discuss larger changes first.** For architecture, new agents, new integrations, or schema changes, open a proposal or ADR in `docs/architecture/`.
3. **Branch** from `main`:
   - `feat/<short-name>`
   - `fix/<short-name>`
   - `docs/<short-name>`
   - `chore/<short-name>`
4. **Make small, focused commits.**
5. **Run tests and linters** locally.
6. **Open a pull request** using the template below.
7. **Respond to review.** At least one maintainer approval is needed to merge.

## 5. Commit Messages

Use [Conventional Commits](https://www.conventionalcommits.org/):

```text
feat(extension): debounce workspace change events
fix(api): reject invalid task transitions
docs(agents): document the agent contract
test(core): add dependency-selection cases
```

Common scopes: `extension`, `api`, `web`, `core`, `agents`, `integrations`, `infra`, `docs`, `packages`.

## 6. Code Standards

### General
- Prefer clear, small, tested units.
- Validate all external input.
- No secrets, tokens, or personal data in code, tests, fixtures, or logs.
- Comment the **why**, not the what.

### TypeScript (web, extension)
- Strict mode on; avoid `any`.
- Share types through `packages/shared-types` and `packages/event-schemas`.
- Follow the repo ESLint and Prettier config.

### Python (backend, core, agents)
- Type hints throughout; Pydantic for data models.
- Format and lint with the repo configuration (for example Ruff and Black).
- Database changes go through Alembic migrations.

### Contracts
- Changes to API, event, or agent schemas must update `packages/` and the relevant docs, and consider backward compatibility and `schema_version`.

## 7. Testing

| Area | Tools |
|---|---|
| Python | Pytest |
| JS/TS | Vitest |
| Browser / E2E | Playwright |
| Accessibility | axe-core |
| Components | Storybook |

Expectations:

- New behaviour has tests; bug fixes include a regression test.
- Cover failure paths: timeouts, malformed input, duplicates, offline.
- Event-driven features include replay tests ([EVENTS.md](docs/EVENTS.md#7-testing)).
- Do not weaken or delete tests to make a change pass.

## 8. Adding Agents, Tools, and Integrations

- New agent: follow [AGENTS.md section 7](docs/AGENTS.md#7-adding-a-new-agent).
- New tool or integration: follow [INTEGRATIONS.md section 8](docs/INTEGRATIONS.md#8-adding-an-integration), including the license and maintenance checklist.
- New event type: follow [EVENTS.md section 8](docs/EVENTS.md#8-adding-an-event-type).

## 9. Documentation

- Update docs in the same PR as the code change.
- Keep claims accurate. Mark unvalidated items as such.
- Place research notes in `docs/research/` and integration findings in `docs/integrations/`.

## 10. Pull Request Template

```markdown
## Summary
What does this change and why?

## Related issue
Closes #

## Area
- [ ] extension  - [ ] api  - [ ] web  - [ ] core  - [ ] agents
- [ ] integrations  - [ ] infra  - [ ] docs  - [ ] packages

## Testing
How was this tested? Include commands and results.

## Checklist
- [ ] Tests added or updated and passing
- [ ] Docs updated
- [ ] No secrets or personal data
- [ ] Inputs and outputs validated (see SECURITY.md)
- [ ] Schema or contract changes versioned
- [ ] Dependencies reviewed for license and maintenance
- [ ] Screenshots or recordings for UI changes
```

## 11. Issue Guidance

**Bug report:** expected vs actual behaviour, steps to reproduce, environment (OS, IDE, versions), logs without secrets.

**Feature request:** the problem, the proposed solution, alternatives considered, and which phase or MVP item it relates to.

## 12. Security Issues

Do **not** open public issues for vulnerabilities. Follow [SECURITY.md section 5](docs/SECURITY.md#5-vulnerability-reporting).

## 13. Review Criteria

Reviewers check that the change:

- Respects component boundaries ([ARCHITECTURE.md](docs/ARCHITECTURE.md#3-component-boundaries)).
- Does not bypass verification or approval.
- Handles errors, retries, and stale data.
- Is tested and documented.
- Is within the current MVP or phase scope.

## 14. Code of Conduct

Be respectful, constructive, and inclusive. Assume good intent, give specific and kind feedback, and focus on the work. Add a `CODE_OF_CONDUCT.md` (for example the Contributor Covenant) before public release.

## 15. License

By contributing, you agree your contributions are licensed under the project license. A license must be chosen before public distribution. Do not contribute code you do not have the right to share.
