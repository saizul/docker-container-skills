# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x | yes |

## What counts as a vulnerability

These skills are run by AI agents on real build systems and servers, so unsafe guidance is
treated like a code vulnerability:

- A script that prints a secret value (ENV/ARG values, environment values from
  `docker inspect` or `docker compose config`, file contents from a build context)
  instead of only its name or path
- A script that writes outside the file it was asked to write, makes network calls, or
  calls Docker or a registry
- Command or code injection: a crafted Dockerfile, JSON file or tag list that makes a
  script execute something
- A `SKILL.md` workflow that tells the agent to push, delete or prune images and tags,
  recreate containers, run privileged containers or change daemon settings without asking
  the user first
- Security advice that is wrong in a way that leaves users exposed, e.g. calling a
  read-only Docker socket mount safe

A check that misses a problem (false negative) is a normal bug: please open an issue.

## Reporting

Please **do not** open a public issue. Use
[GitHub private vulnerability reporting](https://github.com/saizul/docker-container-skills/security/advisories/new)
with the affected skill, version, impact and steps to reproduce. Remove real hostnames,
registry names, image names and secrets from examples.

You will get an answer within 5 working days. Fixes are released as soon as possible and
credited in the changelog unless you prefer otherwise.

Vulnerabilities in Docker, BuildKit or a registry should go to those projects, not here.
