# Contributing to docker-container-skills

Thank you for helping! New checks, new skills, fixes, fixtures from real projects
(redacted) and clearer docs are all welcome.

- [Ways to contribute](#ways-to-contribute)
- [Good first issues](#good-first-issues)
- [Development setup](#development-setup)
- [Repository layout](#repository-layout)
- [Write a new skill](#write-a-new-skill)
- [Quality bar](#quality-bar)
- [Pull request process](#pull-request-process)

## Ways to contribute

| Size | Idea |
| --- | --- |
| 10 minutes | Fix a typo, clarify a workflow step, add a base image to the comparison table |
| 30 minutes | Add a fixture (Dockerfile, history JSON, inspect JSON) that triggers a false positive or a missed finding |
| 1-2 hours | Add a check or option to an existing script (see below) |
| Half a day | Write a new skill from the template |

Comment on an issue before you start so nobody else picks the same one.

## Good first issues

Each of these is self-contained and touches one script and its test file.

1. **dockerfile-optimizer: `--baseline` file.** Accept a JSON file of accepted findings
   (rule + line content) and report only new ones, for gradual adoption in CI.
2. **dockerfile-optimizer: `ARG` that busts the cache early.** Report `low` when an `ARG`
   such as `GIT_SHA`, `BUILD_DATE` or `VERSION` is declared before dependency installs.
3. **dockerfile-optimizer: `EXPOSE` without a listening hint.** Report `info` when the
   final stage has `CMD` but no `EXPOSE` and the base is a web runtime.
4. **image-size-analysis: compare mode.** `analyze_layers.py before.jsonl --compare after.jsonl`
   prints the size difference per layer command.
5. **image-size-analysis: dive `fileList`.** When dive's per-layer `fileList` is present,
   list the 10 largest files of the heaviest layer.
6. **dockerignore-generator: `<Dockerfile>.dockerignore`.** Make `--check --dockerfile docker/api.Dockerfile`
   pick `docker/api.Dockerfile.dockerignore` first, as BuildKit does.
7. **dockerignore-generator: more stacks.** Add Elixir (`mix.exs`), Dart/Flutter
   (`pubspec.yaml`) and Deno (`deno.json`) templates with tests.
8. **multi-arch-builds: `--ignore-variant`.** Treat `linux/arm/v6` and `linux/arm/v7` as
   satisfying `linux/arm` when the flag is set.
9. **healthchecks-and-signals: compose input.** Accept `docker compose config --format json`
   and check `init`, `stop_grace_period` and `healthcheck` per service.
10. **container-runtime-security: Podman.** Add a fixture from `podman inspect` and handle
    any field differences.
11. **registry-and-tagging: ECR input.** Read `aws ecr describe-images` JSON
    (`imageDetails[].imageTags`, `imagePushedAt`, `imageDigest`).
12. **compose-for-dev: `env_file` that is committed.** Warn when an `env_file` path is
    tracked by git (`git ls-files`), passing the list in via an option instead of running git.

## Development setup

```bash
git clone https://github.com/saizul/docker-container-skills.git
cd docker-container-skills
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt

python tools/validate_skills.py   # SKILL.md frontmatter, sections, links, assets, marketplace listing
ruff check . && ruff format --check .
pytest
```

PyYAML is optional; without it the compose template test is skipped. Docker is not needed
for the tests.

To try your changes in Claude Code, either copy a skill to `~/.claude/skills/` or add your
checkout as a local marketplace:

```bash
claude plugin marketplace add ./docker-container-skills
claude plugin install docker-container-skills@docker-container-skills
```

For Codex, copy the skill folder to `~/.agents/skills/`.

## Repository layout

```
.claude-plugin/
  marketplace.json      marketplace + plugin entry listing every skill
  plugin.json           plugin manifest (name, version, author)
skills/<name>/
  SKILL.md              frontmatter + workflow (the part agents read)
  scripts/*.py          standalone helpers, Python 3.8+ stdlib only
  references/*.md       detail loaded on demand
  assets/               templates to copy (compose.yaml)
templates/skill/        copy this to start a new skill
tests/
  test_<skill>.py       one test module per skill
  fixtures/<area>/      Dockerfiles, history/dive/inspect/compose JSON, tag lists
tools/validate_skills.py
```

## Write a new skill

1. Open a "New skill proposal" issue first so we can agree on scope.
2. Copy the template:
   ```bash
   cp -r templates/skill skills/my-skill
   mv skills/my-skill/scripts/your_script.py skills/my-skill/scripts/my_check.py
   ```
3. Edit `SKILL.md`:
   - `name` equals the folder name: lowercase letters, digits, single hyphens, max 64 chars.
   - `description` (max 1024 chars) says **what** it does with concrete keywords and **when**
     to use it, starting the second part with "Use when ...". This text decides whether
     the agent picks the skill, so list the phrases and error messages users actually type.
   - Required sections: `## When to use`, `## When not to use`, `## Workflow`, `## Output`.
   - Workflow steps are imperative and numbered, with exact commands, decision points and
     the point where the agent must ask before changing anything.
   - Keep it under 400 lines; move tables, snippets and long configs to `references/`.
4. Write the script: `argparse` with a useful `--help`, `--json` output, exit codes
   0 (ok) / 1 (findings) / 2 (error), read-only, no network, no Docker calls, never print
   secret values. Read input from a file or `-` (stdin) so users can pipe Docker output in.
5. Add `tests/test_my_skill.py` with fixtures in `tests/fixtures/<area>/`. Cover a bad
   input, a good input with no findings, edge cases and the CLI exit codes.
6. Add the skill to `.claude-plugin/marketplace.json` (`plugins[0].skills`), the README
   skills table, the table in `AGENTS.md`, the bug report dropdown and `CHANGELOG.md`
   under "Unreleased".
7. Run the validator, ruff and pytest.

## Quality bar

- **Grounded in real output.** Field names must match what Docker, buildx, dive and the
  registries actually emit. Build fixtures from real (redacted) output.
- **Safety first.** A skill must never tell the agent to push, delete, prune, recreate
  containers or change daemon settings without showing the command and getting confirmation.
- **Deterministic where it matters.** If a step is "parse this JSON and find X", write a
  script and test it instead of relying on the model reading 5,000 lines of inspect output.
- **Low false positives.** If a check is often wrong, make it `info` or drop it, and
  document known false positives in the skill's references.
- **Fake secrets only.** Build test tokens from pieces in test code so secret scanners do
  not match the repository; never commit real `docker inspect` output.

## Pull request process

1. Fork, create a branch, make focused commits.
2. Make sure CI passes locally (validator, ruff, pytest).
3. Fill in the pull request template.
4. A maintainer reviews within a few days. Small, focused pull requests are merged fastest.

By contributing you agree that your contributions are licensed under the MIT License.
