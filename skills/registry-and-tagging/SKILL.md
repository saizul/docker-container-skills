---
name: registry-and-tagging
description: Tag, pin and clean up container images in a registry. A script computes the exact tags to push for a release (1.4.2, 1.4, 1, latest - floating tags move only when the version is the newest; prereleases and backports never move latest; refuses to overwrite an existing version tag) and plans tag retention as a dry run (keep the newest N releases, the newest patch of the last M minor lines and of every major, prereleases newer than the latest stable, protected tags like latest/main, the newest N sha-/branch/PR tags, age limits; notes tags that share a digest so deleting them frees nothing). Reads crane ls, skopeo list-tags, Docker Hub API and GitHub Packages (gh api) output. Also covers digest pinning, immutable tags, OCI labels, and registry cleanup commands for GHCR, Docker Hub, ECR, GCR/Artifact Registry and Harbor. Use when the user asks how to tag Docker images, whether to use latest, how to pin by digest, which old tags or images to delete, or wants a retention/lifecycle policy for a container registry.
license: MIT
compatibility: Python 3.8+ standard library only. Plans only; never contacts or deletes from a registry.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# Registry and tagging

Tags are names, digests are identities. Push immutable version tags plus a few floating
aliases, deploy by digest, and delete old tags with a written, reviewed plan.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- "How should we tag images?", "is `latest` OK?", "should we pin digests?"
- Releasing a version and deciding which tags to move
- Registry storage costs, "which tags can we delete?", setting a retention/lifecycle policy

## When not to use

- Multi-platform indexes and buildx push mechanics: `multi-arch-builds`
- Image size: `image-size-analysis`
- Signing and provenance policy (cosign, attestations) needs its own review; mention it, do not improvise keys

## Workflow

1. **Agree on a scheme** (details in [references/tagging.md](references/tagging.md)):
   - Immutable: `1.4.2` (never re-pushed), `sha-<short>` per commit.
   - Floating: `1.4`, `1`, `latest` (or `stable`), moved only by release automation.
   - Environments track digests in deploy config, not tags like `prod`.
2. **Plan release tags.**
   ```bash
   crane ls registry.example.com/app > tags.txt            # or: skopeo list-tags docker://...
   python3 scripts/plan_tags.py release 1.4.3 --existing tags.txt
   python3 scripts/plan_tags.py release 2.0.0-rc.1 --existing tags.txt --json
   ```
   Exit 1 when the version tag already exists (never overwrite a release).
3. **Plan retention (dry run).**
   ```bash
   python3 scripts/plan_tags.py retain tags.txt
   gh api --paginate /orgs/ORG/packages/container/app/versions > versions.json
   python3 scripts/plan_tags.py retain versions.json --keep-other 20 --max-age-days 90
   python3 scripts/plan_tags.py retain tags.json --keep-releases 15 --keep-minors 6 --protect 'release-*' --json
   ```
   Every tag gets `keep` or `delete` with reasons. Tags without a known date are kept.
   Check before proposing deletes:
   - Is any delete candidate still deployed? (`kubectl get pods -A -o jsonpath='{..image}'`,
     `docker ps --format '{{.Image}}'` on servers, compose files, Helm values)
   - Is a build cache tag (e.g. `buildcache`) in the list? Protect it.
   - Deleting a tag that shares a digest with a kept tag frees no storage.
4. **Turn the plan into the registry's own mechanism** (lifecycle rules preferred over
   scripts; commands per registry in [references/registries.md](references/registries.md)).
   Show the commands or policy JSON and wait for confirmation: deletes are irreversible
   and break anyone pulling by that tag or digest. You never run deletes yourself unless
   the user explicitly asks and confirms the exact list.
5. **Pin consumers.** Replace `image: app:latest` with `app:1.4.3@sha256:...` in deploy
   configs; get the digest with `docker buildx imagetools inspect app:1.4.3 --format '{{json .Manifest.Digest}}'`
   or `crane digest app:1.4.3`. Let Renovate/Dependabot update pinned digests.

## Output

```
Release 1.4.3 -> push: 1.4.3 1.4 1 latest
Release 1.3.6 (backport) -> push: 1.3.6 1.3   (1 and latest stay on 1.4.3)

Retention plan for ghcr.io/org/app (dry run): keep 24, delete 61
  keep    1.4.3  newest patch of 1.4; newest release of major 1
  keep    main   protected tag
  delete  sha-0011223  179 days old (max 90)
  delete  1.0.0  older release outside the retention window
Equivalent lifecycle rule: <policy JSON / gh commands for review>
```
