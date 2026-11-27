import json
from datetime import datetime, timezone

import pytest

from conftest import FIXTURES, load_script, run_script

SKILL = "registry-and-tagging"
SCRIPT = "plan_tags.py"
m = load_script(SKILL, SCRIPT)
D = FIXTURES / "registry"
NOW = datetime(2026, 11, 27, tzinfo=timezone.utc)
TAGS = [t["tag"] for t in m.load_tags((D / "tags.txt").read_text())]


def actions(plan):
    return {d["tag"]: d["action"] for d in plan["keep"] + plan["delete"]}


@pytest.mark.parametrize(
    "a,b",
    [
        ("1.0.0", "1.0.1"),
        ("1.9.0", "1.10.0"),
        ("1.0.0-rc.1", "1.0.0"),
        ("1.0.0-alpha", "1.0.0-alpha.1"),
        ("1.0.0-alpha.2", "1.0.0-alpha.10"),
        ("1.0.0-alpha.1", "1.0.0-beta"),
        ("1.0.0-rc.1", "1.0.0-rc.2"),
        ("v1.2.3", "v1.2.4"),
    ],
)
def test_semver_order(a, b):
    assert m.Version(a) < m.Version(b)


@pytest.mark.parametrize("bad", ["1.2", "latest", "01.2.3", "1.2.3.4", "sha-abc"])
def test_not_semver(bad):
    with pytest.raises(ValueError):
        m.Version(bad)


def test_release_newest():
    r = m.release_tags("1.4.3", TAGS)
    assert r["tags"] == ["1.4.3", "1.4", "1", "latest"] and r["problems"] == []


def test_release_backport():
    r = m.release_tags("1.3.6", TAGS)
    assert r["tags"] == ["1.3.6", "1.3"]
    assert any("backport" in n for n in r["notes"])


def test_release_old_patch_of_old_minor():
    assert m.release_tags("1.3.5", ["1.3.6", "1.4.0"])["tags"] == ["1.3.5"]


def test_release_new_major():
    assert m.release_tags("2.0.0", TAGS)["tags"] == ["2.0.0", "2.0", "2", "latest"]


def test_release_prerelease_moves_nothing():
    r = m.release_tags("2.1.0-rc.1", TAGS)
    assert r["tags"] == ["2.1.0-rc.1"] and r["notes"]


def test_release_v_prefix_and_custom_latest():
    r = m.release_tags("v3.0.0", [], latest_tag="stable")
    assert r["tags"] == ["v3.0.0", "v3.0", "v3", "stable"]


def test_release_zero_major_note():
    r = m.release_tags("0.4.0", [])
    assert "0" in r["tags"] and any("0.x" in n for n in r["notes"])


def test_release_existing_tag_is_a_problem():
    assert m.release_tags("1.4.2", TAGS)["problems"]


def test_retain_defaults_keep_everything_small():
    plan = m.retain(m.load_tags((D / "tags.txt").read_text()), now=NOW)
    a = actions(plan)
    assert a["latest"] == "keep" and a["1"] == "keep" and a["1.4"] == "keep"
    assert a["2.0.0-rc.1"] == "keep"
    assert a["pr-41"] == "keep"  # no date known


def test_retain_tight_policy():
    plan = m.retain(
        m.load_tags((D / "tags.txt").read_text()), keep_releases=3, keep_minors=2, keep_prereleases=1, now=NOW
    )
    a = actions(plan)
    for kept in ("1.4.2", "1.4.1", "1.4.0", "1.3.5", "0.9.3", "2.0.0-rc.1", "1.4.0-rc.2"):
        assert a[kept] == "keep", kept
    for gone in ("1.3.4", "1.2.9", "1.1.0", "1.0.0", "1.4.0-rc.1", "1.1.0-rc.1"):
        assert a[gone] == "delete", gone


def test_retain_every_tag_has_reason():
    plan = m.retain(m.load_tags((D / "tags.txt").read_text()), keep_releases=1, now=NOW)
    assert all(d["reasons"] for d in plan["keep"] + plan["delete"])
    assert len(plan["keep"]) + len(plan["delete"]) == len(set(TAGS))


def test_retain_ghcr_versions_age_and_digest():
    items = m.load_tags((D / "ghcr-versions.json").read_text())
    assert {"tag": "sha-1111aaa", "created": "2026-11-20T10:00:00Z", "digest": "sha256:1111"} in items
    plan = m.retain(items, keep_other=0, max_age_days=90, now=NOW)
    a = actions(plan)
    assert a["main"] == "keep"
    assert a["pr-12"] == "delete" and a["sha-0011223"] == "delete"
    delete = {d["tag"]: d for d in plan["delete"]}
    assert any("frees no storage" in r for r in delete["sha-1111aaa"]["reasons"])


def test_retain_protect_globs():
    items = [{"tag": t} for t in ("release-2026-01", "nightly", "1.0.0")]
    plan = m.retain(items, protect=["release-*"], now=NOW)
    a = actions(plan)
    assert a["release-2026-01"] == "keep"


def test_hub_format():
    items = m.load_tags((D / "hub.json").read_text())
    assert [i["tag"] for i in items] == ["1.0.1", "1.0.0", "nightly-20260101"]
    plan = m.retain(items, keep_other=0, now=NOW)
    assert actions(plan)["nightly-20260101"] == "delete"


@pytest.mark.parametrize(
    "text,tags",
    [
        ('{"Repository": "x", "Tags": ["1.0.0", "latest"]}', ["1.0.0", "latest"]),
        ('["a", "b"]', ["a", "b"]),
        ('{"tags": ["a"]}', ["a"]),
        ('[{"tag": "a", "created": "2026-01-01"}]', ["a"]),
        ("a\n# comment\n\nb\n", ["a", "b"]),
        ("", []),
        ("[]", []),
    ],
)
def test_load_formats(text, tags):
    assert [t["tag"] for t in m.load_tags(text)] == tags


def test_load_unknown_format():
    with pytest.raises(ValueError):
        m.load_tags('{"something": 1}')


@pytest.mark.parametrize(
    "value,ok",
    [
        ("2026-11-20T10:00:00Z", True),
        ("2026-01-01T00:00:00.000000Z", True),
        ("2026-01-01", True),
        ("yesterday", False),
        (None, False),
    ],
)
def test_parse_time(value, ok):
    assert (m.parse_time(value) is not None) is ok


def test_cli_release(tmp_path):
    r = run_script(SKILL, SCRIPT, "release", "1.4.3", "--existing", str(D / "tags.txt"))
    assert r.returncode == 0 and "1.4.3 1.4 1 latest" in r.stdout
    r = run_script(SKILL, SCRIPT, "release", "1.4.2", "--existing", str(D / "tags.txt"), "--json")
    assert r.returncode == 1 and json.loads(r.stdout)["problems"]
    assert run_script(SKILL, SCRIPT, "release", "not-a-version").returncode == 2
    assert run_script(SKILL, SCRIPT, "release", "1.0.0", "--existing", "-", stdin="0.9.0\n").returncode == 0


def test_cli_retain(tmp_path):
    r = run_script(SKILL, SCRIPT, "retain", str(D / "tags.txt"), "--keep-releases", "2", "--keep-minors", "1")
    assert r.returncode == 0 and "dry run" in r.stdout and "delete  1.0.0" in r.stdout
    r = run_script(SKILL, SCRIPT, "retain", "-", "--json", "--protect", "nightly", stdin="nightly\n1.0.0\n")
    data = json.loads(r.stdout)
    assert {d["tag"] for d in data["keep"]} == {"nightly", "1.0.0"}
    assert run_script(SKILL, SCRIPT, "retain", str(tmp_path / "missing")).returncode == 2


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0
    assert run_script(SKILL, SCRIPT, "retain", "--help").returncode == 0
