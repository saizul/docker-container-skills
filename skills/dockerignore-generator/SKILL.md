---
name: dockerignore-generator
description: Generate a correct .dockerignore for a project and audit what a Docker build context really sends. A script detects the stack (Node, Python, Go, Java/Maven/Gradle, Ruby, PHP/Composer, Rust, .NET), writes a .dockerignore (dry run by default, never overwrites without --merge or --force), and in --check mode applies Docker's own matching rules (**, !exceptions, last match wins, root-anchored patterns) to list secrets that would reach the builder (.env, *.pem, id_rsa, .npmrc, .aws/, .ssh/, terraform state), heavy folders such as node_modules and .git, and the total context size. Never reads or prints file contents. Use when the user has no .dockerignore, sees "Sending build context" or "transferring context" take long, asks whether .env or keys end up in the image, wonders why a pattern in .dockerignore is not working, or sets up Docker for a new project.
license: MIT
compatibility: Python 3.8+ standard library only. Works on the local project folder; Docker is not required.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# .dockerignore generator

The build context is everything the builder can `COPY`. A missing or wrong `.dockerignore`
makes builds slow, busts the cache on irrelevant changes, and puts `.env` files and keys
into images. Generate one, then prove it works with `--check`.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- New Dockerfile, or a project without `.dockerignore`
- "transferring context: 1.2GB", slow `docker build` before the first step
- "Is my .env in the image?", "why does `COPY . .` include node_modules?"
- A `.dockerignore` pattern does not seem to work

## When not to use

- Layer-level size problems in a built image: `image-size-analysis`
- Secrets already pushed in an image: treat it as an incident (rotate first), then fix the ignore file
- `.gitignore` questions: the syntax is similar but the rules differ (see below)

## Workflow

1. **Find the build context.** It is the last argument of `docker build` (usually `.`) or
   `build.context` in compose. The `.dockerignore` must be in the context root (or be
   `<Dockerfile name>.dockerignore` next to the Dockerfile, which takes precedence).
2. **Audit the current state (read-only).**
   ```bash
   python3 scripts/gen_dockerignore.py --check .
   python3 scripts/gen_dockerignore.py --check . --json
   ```
   Exit 1 when secret-like files would be sent. Only paths are printed, never contents.
   If secrets are listed and images were already built from this context, tell the user
   to check pushed images (`docker history`, or `docker run --rm --entrypoint ls IMAGE -la /app`)
   and rotate the secrets: an ignore file does not clean existing images.
3. **Generate.**
   ```bash
   python3 scripts/gen_dockerignore.py .                 # print suggestion (dry run)
   python3 scripts/gen_dockerignore.py . --type node --type python
   python3 scripts/gen_dockerignore.py . --write         # create .dockerignore (refuses to overwrite)
   python3 scripts/gen_dockerignore.py . --write --merge # append only missing lines
   ```
   Show the content and ask before `--write`. With an existing file, prefer `--merge`.
4. **Tailor it.** Remove lines the image really needs, for example:
   - `dist` / `build` when the Dockerfile copies prebuilt output instead of building inside
   - `**/*.md` when the app serves Markdown
   - `**/Dockerfile*` if a build step reads the Dockerfile (rare)
   Keep `!` exceptions after the patterns they override (last match wins).
5. **Verify.**
   ```bash
   python3 scripts/gen_dockerignore.py --check .
   docker build --no-cache --progress=plain . 2>&1 | grep -i 'transferring context'
   ```

## Matching rules that trip people up

Details and examples: [references/syntax.md](references/syntax.md).

- Patterns are anchored at the context root: `node_modules` excludes only `./node_modules`;
  use `**/node_modules` for nested packages. `.gitignore` would match at any depth.
- Last matching line wins; `!README.md` after `*.md` re-includes it.
- Excluding a directory excludes everything inside it; a later `!config/defaults.yaml`
  re-includes one file, but only if no pattern after the exception matches it again.
- Leading `/` and `./` are ignored; there is no trailing-`/` "directory only" meaning.

## Output

```
context: .  .dockerignore: none (everything is sent)
would send 18,412 files, 1.3GB
  HIGH   secret sent to builder: .env
  HIGH   secret sent to builder: deploy/server.pem
  MEDIUM node_modules/ and .git/ included
Proposed .dockerignore (node): <content>
After writing it: 214 files, 2.1MB, no secrets.
```
