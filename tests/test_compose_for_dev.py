import json

import pytest

from conftest import FIXTURES, SKILLS, load_script, run_script

SKILL = "compose-for-dev"
SCRIPT = "compose_dev_check.py"
m = load_script(SKILL, SCRIPT)
D = FIXTURES / "compose"


def model(name, root):
    return json.loads((D / name).read_text().replace("__ROOT__", str(root)))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    (root / "package.json").write_text("{}")
    (root / "package-lock.json").write_text("{}")
    return root


def rules(findings):
    return {(f["service"], f["rule"]) for f in findings}


def test_bad_config(project):
    found = rules(m.check(model("dev-config.json", project)))
    assert {
        ("web", "watch.no-target"),
        ("web", "watch.bind-overlap"),
        ("web", "watch.sync-heavy"),
        ("web", "mount.hides-node-modules"),
        ("web", "watch.no-rebuild"),
        ("web", "depends.not-healthy"),
        ("db", "ports.db-public"),
        ("mailpit", "profiles.tool-always-on"),
    } <= found


def test_good_config(project):
    assert m.check(model("dev-good.json", project)) == []


def test_watch_missing_for_built_service():
    found = rules(m.check({"services": {"api": {"build": {"context": "/x"}}}}))
    assert ("api", "watch.missing") in found


def test_no_watch_hint_for_bind_mount_dev():
    svc = {"build": "/x", "volumes": [{"type": "bind", "source": "/x/src", "target": "/app/src"}]}
    assert ("api", "watch.missing") not in rules(m.check({"services": {"api": svc}}))


def test_anonymous_volume_prevents_node_modules_finding(project):
    svc = {
        "image": "node:22",
        "volumes": [
            {"type": "bind", "source": str(project), "target": "/app"},
            {"type": "volume", "target": "/app/node_modules"},
        ],
    }
    assert ("web", "mount.hides-node-modules") not in rules(m.check({"services": {"web": svc}}))


def test_rebuild_on_whole_context_counts(project):
    svc = {
        "build": {"context": str(project)},
        "develop": {
            "watch": [
                {"action": "sync", "path": str(project / "src"), "target": "/app/src"},
                {"action": "rebuild", "path": str(project)},
            ]
        },
    }
    assert ("web", "watch.no-rebuild") not in rules(m.check({"services": {"web": svc}}))


def test_sync_root_with_ignores_ok(project):
    svc = {
        "build": {"context": str(project)},
        "develop": {
            "watch": [
                {
                    "action": "sync",
                    "path": str(project),
                    "target": "/app",
                    "ignore": ["node_modules/", ".venv/", ".git/"],
                },
                {"action": "rebuild", "path": str(project / "package.json")},
                {"action": "rebuild", "path": str(project / "package-lock.json")},
            ]
        },
    }
    assert m.check({"services": {"web": svc}}) == []


@pytest.mark.parametrize(
    "port,flagged",
    [
        ({"target": 5432, "published": "5432"}, True),
        ({"target": 6379, "published": "6379", "host_ip": "0.0.0.0"}, True),
        ({"target": 3306, "published": "3306", "host_ip": "127.0.0.1"}, False),
        ({"target": 8080, "published": "8080"}, False),
        ({"target": 27017}, False),
    ],
)
def test_db_ports(port, flagged):
    found = rules(m.check({"services": {"db": {"image": "x", "ports": [port]}}}))
    assert (("db", "ports.db-public") in found) is flagged


@pytest.mark.parametrize(
    "name,image,flagged",
    [
        ("adminer", "adminer:4", True),
        ("mail", "axllent/mailpit:v1.21", True),
        ("pgadmin", "dpage/pgadmin4:8", True),
        ("api", "node:22", False),
    ],
)
def test_tool_profiles(name, image, flagged):
    found = rules(m.check({"services": {name: {"image": image}}}))
    assert ((name, "profiles.tool-always-on") in found) is flagged


def test_depends_on_list_form_and_disabled_healthcheck():
    services = {
        "web": {"image": "x", "depends_on": ["db", "cache"]},
        "db": {"image": "postgres:17", "healthcheck": {"test": ["CMD", "pg_isready"]}},
        "cache": {"image": "redis:7", "healthcheck": {"disable": True}},
    }
    found = rules(m.check({"services": services}))
    assert ("web", "depends.not-healthy") in found
    msgs = [f["message"] for f in m.check({"services": services}) if f["rule"] == "depends.not-healthy"]
    assert len(msgs) == 1 and "db" in msgs[0]


def test_template_is_valid_yaml_and_clean(tmp_path):
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load((SKILLS / SKILL / "assets" / "compose.yaml").read_text())
    assert {"app", "db", "mailpit", "adminer", "worker"} <= set(data["services"])
    assert data["services"]["mailpit"]["profiles"] == ["tools"]
    assert all(r.get("target") for r in data["services"]["app"]["develop"]["watch"] if r["action"] != "rebuild")


def test_cli(project, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(model("dev-config.json", project)))
    r = run_script(SKILL, SCRIPT, str(bad), "--json")
    assert r.returncode == 1 and json.loads(r.stdout)["failing"] >= 1
    good = json.dumps(model("dev-good.json", project))
    r = run_script(SKILL, SCRIPT, "-", stdin=good)
    assert r.returncode == 0 and "no findings" in r.stdout
    assert run_script(SKILL, SCRIPT, str(bad), "--fail-on", "high").returncode == 1


def test_cli_errors(tmp_path):
    assert run_script(SKILL, SCRIPT, "-", stdin="{}").returncode == 2
    assert run_script(SKILL, SCRIPT, "-", stdin="not json").returncode == 2
    assert run_script(SKILL, SCRIPT, str(tmp_path / "missing.json")).returncode == 2


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0


def _svc(*ports):
    return {"image": "nginx", "ports": list(ports)}


def test_port_conflict_between_services():
    services = {
        "web": _svc({"target": 3000, "published": "8080", "protocol": "tcp"}),
        "admin": _svc({"target": 80, "published": "8080"}),
        "docs": _svc({"target": 80, "published": "8081", "host_ip": "127.0.0.1"}),
        "api": _svc({"target": 80, "published": "8081", "host_ip": "127.0.0.2"}),
        "dns": _svc({"target": 53, "published": "8080", "protocol": "udp"}),
        "worker": _svc({"target": 9000}),
        "worker2": _svc({"target": 9000}),
    }
    found = [f for f in m.check({"services": services}) if f["rule"] == "ports.conflict"]
    assert [(f["service"], f["severity"]) for f in found] == [("web", "high")]
    assert "also published by admin" in found[0]["message"]


def test_port_conflict_with_ranges_and_any_address():
    services = {
        "a": _svc({"target": 8000, "published": "8000-8005"}),
        "b": _svc({"target": 80, "published": "8003", "host_ip": "127.0.0.1"}),
    }
    found = [f for f in m.check({"services": services}) if f["rule"] == "ports.conflict"]
    assert len(found) == 1 and "8003/tcp" in found[0]["message"]
    assert m.published_ports({"published": "9000-8000"}) == []
    assert m.published_ports({"published": "x"}) == []


def test_ignore_option(tmp_path):
    services = {"a": _svc({"target": 80, "published": "80"}), "b": _svc({"target": 80, "published": "80"})}
    f = tmp_path / "compose.json"
    f.write_text(json.dumps({"services": services}))
    assert run_script(SKILL, SCRIPT, str(f)).returncode == 1
    r = run_script(SKILL, SCRIPT, str(f), "--ignore", "ports.conflict", "--json")
    assert r.returncode == 0 and json.loads(r.stdout)["findings"] == []
