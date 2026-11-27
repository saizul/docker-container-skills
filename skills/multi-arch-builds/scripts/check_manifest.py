#!/usr/bin/env python3
"""Check that a pushed image index (manifest list) contains the platforms you need.

Input (file or - for stdin): the raw JSON from either
  docker buildx imagetools inspect --raw IMAGE:TAG
  docker manifest inspect IMAGE:TAG
Handles OCI image indexes and Docker manifest lists, skips BuildKit attestation manifests
(provenance / SBOM, platform unknown/unknown) and reports whether they exist.

Read-only; never calls a registry. Exit codes: 0 = all required platforms present,
1 = missing platforms or single-platform image, 2 = unreadable input.
"""

from __future__ import annotations

import argparse
import json
import sys

INDEX_TYPES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
SINGLE_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}


def platform_str(p: dict) -> str:
    s = f"{p.get('os', '?')}/{p.get('architecture', '?')}"
    if p.get("variant"):
        s += f"/{p['variant']}"
    return s


def normalize(spec: str) -> str:
    """linux/arm64/v8 == linux/arm64; linux/arm == linux/arm/v7 (Docker's defaults)."""
    parts = spec.strip().lower().split("/")
    if len(parts) == 3 and parts[1] == "arm64" and parts[2] == "v8":
        parts = parts[:2]
    if len(parts) == 2 and parts[1] == "arm":
        parts.append("v7")
    if len(parts) == 3 and parts[1] == "amd64" and parts[2] == "v1":
        parts = parts[:2]
    return "/".join(parts)


def analyze(doc: dict, required: list[str]) -> dict:
    media = doc.get("mediaType", "")
    manifests = doc.get("manifests")
    if manifests is None or (media and media in SINGLE_TYPES):
        return {
            "kind": "single-manifest",
            "platforms": [],
            "attestations": 0,
            "missing": [normalize(r) for r in required],
            "problems": [
                "this is a single-platform manifest, not an index: build with "
                "'docker buildx build --platform linux/amd64,linux/arm64 --push' (or a manifest list)"
            ],
        }
    platforms, attest, problems = [], 0, []
    for m in manifests:
        plat = m.get("platform") or {}
        ann = m.get("annotations") or {}
        if ann.get("vnd.docker.reference.type") == "attestation-manifest" or (
            plat.get("os") == "unknown" and plat.get("architecture") == "unknown"
        ):
            attest += 1
            continue
        platforms.append(
            {"platform": normalize(platform_str(plat)), "digest": m.get("digest", ""), "size": m.get("size")}
        )
    seen = [p["platform"] for p in platforms]
    dupes = sorted({p for p in seen if seen.count(p) > 1})
    for d in dupes:
        problems.append(f"platform {d} appears more than once in the index")
    req = [normalize(r) for r in required]
    missing = [r for r in req if r not in seen]
    for r in missing:
        problems.append(f"required platform {r} is missing")
    return {
        "kind": "index" if media in INDEX_TYPES or not media else media,
        "platforms": platforms,
        "attestations": attest,
        "missing": missing,
        "problems": problems,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="Example: docker buildx imagetools inspect --raw ghcr.io/me/app:1.4.0 | check_manifest.py -",
    )
    p.add_argument("input", help="raw manifest/index JSON file, or - for stdin")
    p.add_argument(
        "--platform",
        default="linux/amd64,linux/arm64",
        help="comma-separated required platforms (default: linux/amd64,linux/arm64)",
    )
    p.add_argument("--require-attestations", action="store_true", help="fail when no provenance/SBOM is attached")
    p.add_argument("--json", action="store_true", help="print JSON")
    args = p.parse_args(argv)
    try:
        if args.input == "-":
            doc = json.load(sys.stdin)
        else:
            with open(args.input, encoding="utf-8") as fh:
                doc = json.load(fh)
        if not isinstance(doc, dict):
            raise ValueError("expected a JSON object")
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    required = [x for x in args.platform.split(",") if x.strip()]
    report = analyze(doc, required)
    if args.require_attestations and report["kind"] != "single-manifest" and not report["attestations"]:
        report["problems"].append("no attestation manifests (build with --provenance=true --sbom=true)")
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"kind: {report['kind']}")
        for pl in report["platforms"]:
            print(f"  {pl['platform']:<16} {pl['digest'][:19]}")
        print(f"attestation manifests: {report['attestations']}")
        for prob in report["problems"]:
            print(f"FAIL {prob}")
        if not report["problems"]:
            print("OK: all required platforms present: " + ", ".join(normalize(r) for r in required))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
