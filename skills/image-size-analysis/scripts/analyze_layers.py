#!/usr/bin/env python3
"""Rank the heaviest layers of a container image and suggest fixes.

Input (file or - for stdin), detected automatically:
  * docker history --no-trunc --format json IMAGE      (one JSON object per line)
  * docker history --no-trunc --format '{{json .}}' IMAGE
  * docker history ... output wrapped in a JSON array
  * dive IMAGE --json out.json                          (layers, wasted space, duplicated files)

Read-only; never calls docker. Exit codes: 0 = ok, 1 = budget exceeded or findings at or
above --fail-on, 2 = unreadable input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]
UNITS = {
    "": 1,
    "b": 1,
    "kb": 1000,
    "k": 1000,
    "mb": 1000**2,
    "m": 1000**2,
    "gb": 1000**3,
    "g": 1000**3,
    "tb": 1000**4,
    "kib": 1024,
    "mib": 1024**2,
    "gib": 1024**3,
}

# (pattern on the layer command, min layer bytes, severity, id, suggestion)
HINTS = [
    (
        r"\bapt(-get)?\s+(?:-\S+\s+)*install\b",
        20_000_000,
        "medium",
        "apt.layer",
        "apt layer: add --no-install-recommends, remove /var/lib/apt/lists/* in the same RUN, "
        "and move compilers (build-essential, gcc) to a build stage.",
    ),
    (
        r"\bapk\s+(?:-\S+\s+)*add\b",
        20_000_000,
        "medium",
        "apk.layer",
        "apk layer: use 'apk add --no-cache' and '--virtual .build-deps ... && apk del .build-deps' "
        "for build-only packages.",
    ),
    (
        r"(?<!uv )\bpip3?\s+install\b",
        30_000_000,
        "medium",
        "pip.layer",
        "pip layer: add --no-cache-dir, install into a venv in a build stage and COPY the venv; "
        "check for CUDA/torch wheels you do not need (use CPU wheels).",
    ),
    (
        r"\b(npm\s+(ci|install|i)|yarn(\s+install)?|pnpm\s+(install|i))\b",
        50_000_000,
        "medium",
        "node_modules.layer",
        "node_modules layer: install production deps only (npm ci --omit=dev) in the runtime stage, "
        "or copy a pruned node_modules from a build stage.",
    ),
    (
        r"\bchown\s+(-\S*R\S*|--recursive)\b|\bchmod\s+(-\S*R\S*|--recursive)\b",
        5_000_000,
        "high",
        "chown.duplicate",
        "recursive chown/chmod rewrites every file into a new layer (size counted twice); "
        "use COPY --chown / COPY --chmod instead.",
    ),
    (
        r"\b(COPY|ADD)\b.*\s(\.|\./)\s+\S+\s*$|copy\s+dir:|COPY \. ",
        50_000_000,
        "medium",
        "copy.context",
        "large COPY of the build context: check .dockerignore (node_modules, .git, build output, data files) "
        "and copy only what the runtime needs.",
    ),
    (
        r"\b(go\s+build|cargo\s+build|mvn\b|gradle\b|npm\s+run\s+build|dotnet\s+publish|make\b)",
        50_000_000,
        "medium",
        "build.in-runtime",
        "build step in the final image: move it to a build stage and COPY --from only the binary/artifacts.",
    ),
    (
        r"\b(curl|wget)\b.*\.(tar|tgz|zip|gz|xz)\b",
        20_000_000,
        "low",
        "download.archive",
        "downloaded archive: extract and delete it in the same RUN (or use ADD --checksum + a build stage).",
    ),
]
RM_RE = re.compile(r"\brm\s+-\S*r\S*f?\b|\brm\s+-\S*f\S*r\b")


def parse_size(value) -> int:
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip().replace(",", "")
    m = re.match(r"^([0-9]*\.?[0-9]+)\s*([A-Za-z]*)$", s)
    if not m:
        raise ValueError(f"cannot parse size {value!r}")
    unit = m.group(2).lower()
    if unit not in UNITS:
        raise ValueError(f"unknown size unit in {value!r}")
    return int(float(m.group(1)) * UNITS[unit])


def human(n: float) -> str:
    for unit in ("B", "kB", "MB", "GB"):
        if abs(n) < 1000 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1000
    return f"{n:.1f}GB"


def clean_command(cmd: str) -> str:
    cmd = cmd or ""
    cmd = re.sub(r"^(/bin/sh -c )?#\(nop\)\s*", "", cmd.strip())
    cmd = re.sub(r"^(RUN )?/bin/(ba)?sh -c ", "RUN ", cmd)
    cmd = re.sub(r"\s*# buildkit$", "", cmd)
    return re.sub(r"\s+", " ", cmd).strip()


def load(text: str) -> dict:
    """Return {'source': 'docker-history'|'dive', 'layers': [...], 'image': {...}} in build order."""
    text = text.strip()
    if not text:
        raise ValueError("empty input")
    data = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        rows = []
        for n, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"line {n} is not JSON: {exc}") from exc
        data = rows
    if isinstance(data, dict) and "layer" in data:
        layers = []
        for i, layer in enumerate(data.get("layer") or []):
            layers.append(
                {
                    "index": layer.get("index", i),
                    "id": layer.get("digestId") or layer.get("id") or "",
                    "size": int(layer.get("sizeBytes") or 0),
                    "command": clean_command(layer.get("command", "")),
                }
            )
        img = data.get("image") or {}
        return {
            "source": "dive",
            "layers": layers,
            "image": {
                "size": int(img.get("sizeBytes") or sum(x["size"] for x in layers)),
                "inefficient": int(img.get("inefficientBytes") or 0),
                "efficiency": img.get("efficiencyScore"),
                "files": [
                    {"file": f.get("file", ""), "count": int(f.get("count", 0)), "size": int(f.get("sizeBytes", 0))}
                    for f in (img.get("fileReference") or [])
                ],
            },
        }
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ValueError("expected docker history JSON lines or dive --json output")
    if data and not any(k in data[0] for k in ("CreatedBy", "Size")):
        raise ValueError("JSON does not look like docker history output (no CreatedBy/Size)")
    rows = list(reversed(data))  # docker history lists newest first
    layers = []
    for i, r in enumerate(rows):
        layers.append(
            {
                "index": i,
                "id": r.get("ID", ""),
                "size": parse_size(r.get("Size", 0)),
                "command": clean_command(r.get("CreatedBy", "")),
            }
        )
    return {"source": "docker-history", "layers": layers, "image": {"size": sum(x["size"] for x in layers)}}


def analyze(model: dict, top: int = 10, budget: int | None = None) -> dict:
    layers = model["layers"]
    total = model["image"]["size"] or 1
    findings = []
    for layer in layers:
        cmd = layer["command"]
        for pattern, min_size, sev, hid, text in HINTS:
            if layer["size"] >= min_size and re.search(pattern, cmd, re.I):
                findings.append(
                    {
                        "severity": sev,
                        "id": hid,
                        "layer": layer["index"],
                        "size": layer["size"],
                        "suggestion": text,
                    }
                )
        if layer["size"] == 0 and RM_RE.search(cmd) and layer["index"] > 0:
            prev_big = [x for x in layers[: layer["index"]] if x["size"] >= 10_000_000]
            if prev_big:
                findings.append(
                    {
                        "severity": "medium",
                        "id": "rm.separate-layer",
                        "layer": layer["index"],
                        "size": 0,
                        "suggestion": "files deleted in a later layer still ship in the earlier one; delete them in "
                        "the same RUN that creates them, or use a multi-stage build.",
                    }
                )
    img = model["image"]
    if model["source"] == "dive":
        if img.get("inefficient", 0) >= 10_000_000:
            findings.append(
                {
                    "severity": "medium",
                    "id": "dive.wasted",
                    "layer": None,
                    "size": img["inefficient"],
                    "suggestion": f"{human(img['inefficient'])} wasted (files overwritten or deleted in later layers); "
                    "see the duplicated files below.",
                }
            )
    base_layers = [x for x in layers if x["command"].startswith(("ADD file:", "|", "ADD rootfs"))]
    if layers and layers[0]["size"] >= 0.5 * total and total >= 300_000_000:
        findings.append(
            {
                "severity": "low",
                "id": "base.heavy",
                "layer": layers[0]["index"],
                "size": layers[0]["size"],
                "suggestion": "the base image is over half the size: try a -slim, -alpine, distroless or chiseled "
                "base, or 'scratch' for static binaries.",
            }
        )
    ranked = sorted(layers, key=lambda x: -x["size"])[:top]
    for x in ranked:
        x["percent"] = round(100.0 * x["size"] / total, 1)
    budget_exceeded = budget is not None and img["size"] > budget
    if budget_exceeded:
        findings.append(
            {
                "severity": "high",
                "id": "budget.exceeded",
                "layer": None,
                "size": img["size"],
                "suggestion": f"image is {human(img['size'])}, over the budget of {human(budget)}.",
            }
        )
    findings.sort(key=lambda f: (-SEVERITIES.index(f["severity"]), -(f["size"] or 0)))
    dupes = sorted(img.get("files") or [], key=lambda f: -f["size"])[:top]
    return {
        "source": model["source"],
        "total_size": img["size"],
        "layer_count": len(layers),
        "empty_layers": sum(1 for x in layers if x["size"] == 0),
        "base_layers": len(base_layers),
        "efficiency": img.get("efficiency"),
        "wasted_bytes": img.get("inefficient"),
        "top_layers": ranked,
        "duplicated_files": dupes,
        "findings": findings,
        "budget_exceeded": budget_exceeded,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="Example: docker history --no-trunc --format json myapp:1.2 | analyze_layers.py -",
    )
    p.add_argument("input", help="docker history JSON / dive --json file, or - for stdin")
    p.add_argument("--top", type=int, default=10, help="how many layers to rank (default 10)")
    p.add_argument("--budget", help="maximum image size, e.g. 250MB; exit 1 when exceeded")
    p.add_argument("--fail-on", choices=SEVERITIES + ["never"], default="never", help="severity that makes exit 1")
    p.add_argument("--json", action="store_true", help="print JSON")
    args = p.parse_args(argv)
    try:
        if args.input == "-":
            text = sys.stdin.read()
        else:
            with open(args.input, encoding="utf-8") as fh:
                text = fh.read()
        budget = parse_size(args.budget) if args.budget else None
        model = load(text)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    report = analyze(model, args.top, budget)
    failing = report["budget_exceeded"]
    if args.fail_on != "never":
        t = SEVERITIES.index(args.fail_on)
        failing = failing or any(SEVERITIES.index(f["severity"]) >= t for f in report["findings"])
    if args.json:
        print(json.dumps(report, indent=2))
        return 1 if failing else 0
    print(
        f"image: {human(report['total_size'])} in {report['layer_count']} layers "
        f"({report['empty_layers']} metadata-only), source: {report['source']}"
    )
    if report["efficiency"] is not None:
        print(f"dive efficiency: {report['efficiency']:.1%}, wasted: {human(report['wasted_bytes'] or 0)}")
    print("\nheaviest layers:")
    for x in report["top_layers"]:
        if x["size"] == 0:
            continue
        print(f"  #{x['index']:<3} {human(x['size']):>9} {x['percent']:5.1f}%  {x['command'][:110]}")
    if report["duplicated_files"]:
        print("\nfiles present in several layers (dive):")
        for f in report["duplicated_files"]:
            print(f"  {human(f['size']):>9} x{f['count']}  {f['file']}")
    if report["findings"]:
        print("\nsuggestions:")
        for f in report["findings"]:
            where = f"layer #{f['layer']}" if f["layer"] is not None else "image"
            print(f"  {f['severity'].upper():6} {f['id']} ({where}, {human(f['size'])}): {f['suggestion']}")
    else:
        print("\nno suggestions")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
