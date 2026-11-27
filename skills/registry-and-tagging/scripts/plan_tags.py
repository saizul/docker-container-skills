#!/usr/bin/env python3
"""Plan image tags: which tags to push for a release, and which old tags a retention policy keeps.

Two modes:
  release   plan_tags.py release 1.4.2 --existing tags.txt
            -> the tags to push: 1.4.2, 1.4, 1 and latest (only when 1.4.2 is the newest
               stable release; prereleases never move floating tags)
  retain    plan_tags.py retain tags.json [--keep-releases 10 --keep-minors 5 ...]
            -> a keep/delete plan with a reason for every tag (dry run, deletes nothing)

Tag lists can be plain text (one per line, e.g. 'crane ls' output), a JSON list of strings,
'skopeo list-tags' JSON ({"Tags": [...]}), Docker Hub API JSON ({"results": [...]}),
GitHub Packages versions JSON ('gh api .../versions'), or a JSON list of
{"tag"/"name", "created"/"last_updated", "digest"} objects.

Never contacts a registry. Exit codes: 0 = ok, 1 = release mode found a problem
(the version tag already exists), 2 = error (unreadable input, version is not semver).
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import sys
from datetime import datetime, timezone

SEMVER = re.compile(
    r"^(?P<v>v?)(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+(?P<build>[0-9A-Za-z.-]+))?$"
)
FLOATING = re.compile(r"^v?(0|[1-9]\d*)(\.(0|[1-9]\d*))?$")
DEFAULT_PROTECT = ["latest", "stable", "edge", "main", "master", "prod", "production"]


@functools.total_ordering
class Version:
    def __init__(self, tag: str):
        m = SEMVER.match(tag)
        if not m:
            raise ValueError(f"not a semver tag: {tag}")
        self.tag = tag
        self.prefix = m.group("v")
        self.major, self.minor, self.patch = int(m.group("major")), int(m.group("minor")), int(m.group("patch"))
        self.pre = m.group("pre")

    def key(self):
        pre_key = (1,) if self.pre is None else (0, *(_pre_part(p) for p in self.pre.split(".")))
        return (self.major, self.minor, self.patch, pre_key)

    def __lt__(self, other):
        return self.key() < other.key()

    def __eq__(self, other):
        return isinstance(other, Version) and self.key() == other.key()

    def __hash__(self):
        return hash(self.key())


def _pre_part(p: str):
    return (0, int(p), "") if p.isdigit() else (1, 0, p)


def parse_time(value) -> datetime | None:
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        try:
            dt = datetime.fromisoformat(s.split(".")[0])
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def load_tags(text: str) -> list[dict]:
    text = text.strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return [{"tag": ln.strip()} for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    if isinstance(data, dict):
        if "Tags" in data:
            data = data["Tags"]
        elif "results" in data:
            data = data["results"]
        elif "tags" in data:
            data = data["tags"]
    out = []
    for item in data if isinstance(data, list) else []:
        if isinstance(item, str):
            out.append({"tag": item})
        elif isinstance(item, dict):
            container_tags = ((item.get("metadata") or {}).get("container") or {}).get("tags")
            created = (
                item.get("created") or item.get("last_updated") or item.get("created_at") or item.get("updated_at")
            )
            if container_tags is not None:  # GitHub Packages: one version (digest) with several tags
                for t in container_tags:
                    out.append({"tag": t, "created": created, "digest": item.get("name")})
                continue
            tag = item.get("tag") or item.get("name")
            if tag:
                out.append({"tag": tag, "created": created, "digest": item.get("digest")})
    if not out and not (isinstance(data, list) and not data):
        raise ValueError("unrecognised tag list format")
    return out


def release_tags(version: str, existing: list[str], latest_tag: str = "latest") -> dict:
    v = Version(version)
    problems = []
    if version in existing:
        problems.append(f"{version} already exists; never overwrite a version tag (immutability)")
    stable = []
    for t in existing:
        try:
            ev = Version(t)
        except ValueError:
            continue
        if ev.pre is None:
            stable.append(ev)
    p = v.prefix
    tags = [version]
    notes = []
    if v.pre is not None:
        notes.append("prerelease: floating tags (major, minor, latest) are not moved")
    else:
        same_minor = [e for e in stable if (e.major, e.minor) == (v.major, v.minor)]
        same_major = [e for e in stable if e.major == v.major]
        if not same_minor or max(same_minor) < v:
            tags.append(f"{p}{v.major}.{v.minor}")
        else:
            notes.append(f"{p}{v.major}.{v.minor} stays on {max(same_minor).tag} (newer patch exists)")
        if not same_major or max(same_major) < v:
            tags.append(f"{p}{v.major}")
        else:
            notes.append(f"{p}{v.major} stays on {max(same_major).tag} (newer release exists)")
        if not stable or max(stable) < v:
            tags.append(latest_tag)
        else:
            notes.append(f"{latest_tag} stays on {max(stable).tag} (this is a backport)")
        if v.major == 0:
            notes.append(f"0.x: '{p}0' floats across breaking changes; consumers should pin {p}0.{v.minor} or more")
    return {"version": version, "tags": tags, "notes": notes, "problems": problems}


def retain(
    items: list[dict],
    keep_releases: int = 10,
    keep_minors: int = 5,
    keep_prereleases: int = 3,
    keep_other: int = 10,
    max_age_days: int | None = None,
    protect: list[str] | None = None,
    now: datetime | None = None,
) -> dict:
    protect = DEFAULT_PROTECT if protect is None else protect
    now = now or datetime.now(timezone.utc)
    decisions: dict[str, dict] = {}
    by_tag = {}
    for it in items:
        by_tag.setdefault(it["tag"], it)

    def keep(tag, reason):
        decisions.setdefault(tag, {"tag": tag, "action": "keep", "reasons": []})
        decisions[tag]["action"] = "keep"
        decisions[tag]["reasons"].append(reason)

    def delete(tag, reason):
        if tag not in decisions:
            decisions[tag] = {"tag": tag, "action": "delete", "reasons": [reason]}

    releases, pres, others = [], [], []
    for tag in by_tag:
        if any(re.fullmatch(p.replace("*", ".*"), tag) for p in protect):
            keep(tag, "protected tag")
            continue
        if FLOATING.match(tag):
            keep(tag, "floating version alias")
            continue
        try:
            v = Version(tag)
        except ValueError:
            others.append(tag)
            continue
        (releases if v.pre is None else pres).append(v)

    releases.sort(reverse=True)
    for v in releases[:keep_releases]:
        keep(v.tag, f"one of the newest {keep_releases} releases")
    minors_seen: list[tuple[int, int]] = []
    majors_seen: set[int] = set()
    for v in releases:
        mm = (v.major, v.minor)
        if mm not in minors_seen:
            minors_seen.append(mm)
            if len(minors_seen) <= keep_minors:
                keep(v.tag, f"newest patch of {v.prefix}{v.major}.{v.minor}")
        if v.major not in majors_seen:
            majors_seen.add(v.major)
            keep(v.tag, f"newest release of major {v.major}")
    for v in releases:
        delete(v.tag, "older release outside the retention window")

    newest_stable = releases[0] if releases else None
    pres.sort(reverse=True)
    old_pres = 0
    for v in pres:
        if newest_stable is None or newest_stable < v:
            keep(v.tag, "prerelease newer than the newest stable release")
            continue
        old_pres += 1
        if old_pres <= keep_prereleases:
            keep(v.tag, f"one of the newest {keep_prereleases} prereleases")
        else:
            delete(v.tag, "superseded prerelease")

    def created(tag):
        return parse_time(by_tag[tag].get("created"))

    dated = sorted((t for t in others if created(t)), key=created, reverse=True)
    undated = [t for t in others if not created(t)]
    for i, t in enumerate(dated):
        age = (now - created(t)).days
        if max_age_days is not None and age > max_age_days:
            delete(t, f"{age} days old (max {max_age_days})")
        elif i < keep_other:
            keep(t, f"one of the newest {keep_other} non-release tags")
        else:
            delete(t, f"older than the newest {keep_other} non-release tags")
    for t in undated:
        keep(t, "no creation date known: kept (review manually)")

    kept_digests = {by_tag[t].get("digest") for t, d in decisions.items() if d["action"] == "keep"}
    for t, d in decisions.items():
        dig = by_tag[t].get("digest")
        if d["action"] == "delete" and dig and dig in kept_digests:
            d["reasons"].append("same digest as a kept tag: removing this tag frees no storage")
    plan = sorted(decisions.values(), key=lambda d: (d["action"], d["tag"]))
    return {
        "keep": [d for d in plan if d["action"] == "keep"],
        "delete": [d for d in plan if d["action"] == "delete"],
    }


def read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("release", help="tags to push for a new version")
    r.add_argument("version", help="semver version, e.g. 1.4.2 or v1.4.2 or 2.0.0-rc.1")
    r.add_argument("--existing", help="file with existing tags (any supported format), or - for stdin")
    r.add_argument("--latest-tag", default="latest", help="name of the 'newest stable' tag (default: latest)")
    r.add_argument("--json", action="store_true", help="print JSON")
    k = sub.add_parser("retain", help="keep/delete plan for existing tags (dry run)")
    k.add_argument("tags", help="tag list file (any supported format), or - for stdin")
    k.add_argument("--keep-releases", type=int, default=10, help="newest stable releases to keep (default 10)")
    k.add_argument("--keep-minors", type=int, default=5, help="minor lines whose newest patch is kept (default 5)")
    k.add_argument("--keep-prereleases", type=int, default=3, help="old prereleases to keep (default 3)")
    k.add_argument("--keep-other", type=int, default=10, help="newest non-semver tags to keep (default 10)")
    k.add_argument("--max-age-days", type=int, help="delete non-semver tags older than this")
    k.add_argument(
        "--protect",
        action="append",
        help="tag or glob that is never deleted (repeatable; default: " + ", ".join(DEFAULT_PROTECT) + ")",
    )
    k.add_argument("--json", action="store_true", help="print JSON")
    args = p.parse_args(argv)
    try:
        if args.mode == "release":
            existing = [t["tag"] for t in load_tags(read(args.existing))] if args.existing else []
            result = release_tags(args.version, existing, args.latest_tag)
        else:
            items = load_tags(read(args.tags))
            result = retain(
                items,
                args.keep_releases,
                args.keep_minors,
                args.keep_prereleases,
                args.keep_other,
                args.max_age_days,
                args.protect,
            )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    elif args.mode == "release":
        print("tags to push: " + " ".join(result["tags"]))
        for n in result["notes"]:
            print(f"  note: {n}")
        for pr in result["problems"]:
            print(f"  FAIL {pr}")
    else:
        print(f"keep {len(result['keep'])}, delete {len(result['delete'])} (dry run: nothing was deleted)")
        for d in result["keep"]:
            print(f"  keep    {d['tag']:<28} {'; '.join(d['reasons'])}")
        for d in result["delete"]:
            print(f"  delete  {d['tag']:<28} {'; '.join(d['reasons'])}")
    if args.mode == "release" and result["problems"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
