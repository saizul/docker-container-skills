import json

import pytest

from conftest import FIXTURES, load_script, run_script

SKILL = "multi-arch-builds"
SCRIPT = "check_manifest.py"
m = load_script(SKILL, SCRIPT)
D = FIXTURES / "manifests"


def load(name):
    return json.loads((D / name).read_text())


def test_oci_index_with_attestation():
    r = m.analyze(load("index-multi.json"), ["linux/amd64", "linux/arm64"])
    assert r["problems"] == []
    assert [p["platform"] for p in r["platforms"]] == ["linux/amd64", "linux/arm64"]
    assert r["attestations"] == 1


def test_docker_manifest_list_missing_arm64():
    r = m.analyze(load("list-amd64-only.json"), ["linux/amd64", "linux/arm64"])
    assert r["missing"] == ["linux/arm64"]
    assert any("linux/arm64" in p for p in r["problems"])


def test_arm_v7_normalized():
    r = m.analyze(load("list-amd64-only.json"), ["linux/arm"])
    assert r["problems"] == []


def test_single_manifest():
    r = m.analyze(load("single.json"), ["linux/amd64"])
    assert r["kind"] == "single-manifest" and r["problems"]


@pytest.mark.parametrize(
    "spec,norm",
    [
        ("linux/arm64/v8", "linux/arm64"),
        ("linux/arm64", "linux/arm64"),
        ("linux/arm", "linux/arm/v7"),
        ("LINUX/AMD64", "linux/amd64"),
        ("linux/amd64/v1", "linux/amd64"),
        ("linux/arm/v6", "linux/arm/v6"),
        ("windows/amd64", "windows/amd64"),
    ],
)
def test_normalize(spec, norm):
    assert m.normalize(spec) == norm


def test_duplicate_platform():
    doc = {
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {"digest": "sha256:1", "platform": {"os": "linux", "architecture": "amd64"}},
            {"digest": "sha256:2", "platform": {"os": "linux", "architecture": "amd64"}},
        ],
    }
    r = m.analyze(doc, ["linux/amd64"])
    assert any("more than once" in p for p in r["problems"])


def test_attestation_detected_by_platform_only():
    doc = {"manifests": [{"digest": "sha256:1", "platform": {"os": "unknown", "architecture": "unknown"}}]}
    r = m.analyze(doc, [])
    assert r["attestations"] == 1 and r["platforms"] == []


def test_cli_ok_and_json():
    r = run_script(SKILL, SCRIPT, str(D / "index-multi.json"))
    assert r.returncode == 0 and "OK" in r.stdout
    j = json.loads(run_script(SKILL, SCRIPT, str(D / "index-multi.json"), "--json").stdout)
    assert j["attestations"] == 1


def test_cli_failures():
    assert run_script(SKILL, SCRIPT, str(D / "list-amd64-only.json")).returncode == 1
    assert run_script(SKILL, SCRIPT, str(D / "single.json")).returncode == 1
    r = run_script(SKILL, SCRIPT, str(D / "list-amd64-only.json"), "--platform", "linux/amd64")
    assert r.returncode == 0


def test_cli_require_attestations():
    assert run_script(SKILL, SCRIPT, str(D / "index-multi.json"), "--require-attestations").returncode == 0
    r = run_script(
        SKILL, SCRIPT, str(D / "list-amd64-only.json"), "--platform", "linux/amd64", "--require-attestations"
    )
    assert r.returncode == 1 and "attestation" in r.stdout


def test_cli_stdin_and_errors(tmp_path):
    text = (D / "index-multi.json").read_text()
    assert run_script(SKILL, SCRIPT, "-", stdin=text).returncode == 0
    assert run_script(SKILL, SCRIPT, "-", stdin="[1]").returncode == 2
    assert run_script(SKILL, SCRIPT, "-", stdin="nope").returncode == 2
    assert run_script(SKILL, SCRIPT, str(tmp_path / "missing.json")).returncode == 2


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0
