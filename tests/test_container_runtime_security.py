import copy
import json

import pytest

from conftest import FIXTURES, load_script, run_script

SKILL = "container-runtime-security"
SCRIPT = "audit_inspect.py"
m = load_script(SKILL, SCRIPT)
D = FIXTURES / "inspect"
HARDENED = json.loads((D / "hardened.json").read_text())


def rules(container):
    return {f["rule"] for f in m.audit_container(container)}


def variant(**host):
    c = copy.deepcopy(HARDENED)
    c["HostConfig"].update(host)
    return c


def test_risky_fixture():
    (c,) = m.load((D / "risky.json").read_text())
    found = rules(c)
    assert {
        "privileged",
        "host-network",
        "host-pid",
        "docker-socket",
        "sensitive-mount",
        "host-device",
        "root-user",
        "cap-add",
        "seccomp-unconfined",
        "no-new-privileges",
        "writable-rootfs",
        "no-memory-limit",
        "no-pids-limit",
        "port-all-interfaces",
        "secret-env",
    } <= found


def test_hardened_fixture_clean():
    assert m.audit_container(HARDENED) == []


def test_secret_values_never_printed():
    r = run_script(SKILL, SCRIPT, str(D / "risky.json"), "--json")
    assert "fake-value" not in r.stdout and "ADMIN_PASSWORD" in r.stdout
    assert "DB_PASSWORD_FILE" not in r.stdout


def test_container_name_from_inspect():
    f = m.audit_container(variant(Privileged=True))
    assert f[0]["container"] == "api"


@pytest.mark.parametrize(
    "cap,sev",
    [("SYS_ADMIN", "critical"), ("CAP_SYS_PTRACE", "high"), ("net_admin", "medium"), ("ALL", "critical")],
)
def test_capabilities(cap, sev):
    found = [f for f in m.audit_container(variant(CapAdd=[cap])) if f["rule"] == "cap-add"]
    assert found and found[0]["severity"] == sev


def test_net_bind_service_is_fine():
    assert "cap-add" not in rules(variant(CapAdd=["NET_BIND_SERVICE", "CHOWN"]))


@pytest.mark.parametrize(
    "mode,rule", [("NetworkMode", "host-network"), ("IpcMode", "host-ipc"), ("UTSMode", "host-uts")]
)
def test_host_namespaces(mode, rule):
    assert rule in rules(variant(**{mode: "host"}))


def test_userns_host():
    assert "host-userns" in rules(variant(UsernsMode="host"))


@pytest.mark.parametrize(
    "bind,rule,sev",
    [
        ("/var/run/docker.sock:/var/run/docker.sock:ro", "docker-socket", "critical"),
        ("/run/containerd/containerd.sock:/c.sock", "docker-socket", "critical"),
        ("/:/host", "sensitive-mount", "high"),
        ("/etc:/etc:ro", "sensitive-mount", "medium"),
        ("/var/lib/docker:/docker", "sensitive-mount", "high"),
    ],
)
def test_binds_without_mounts(bind, rule, sev):
    c = variant(Binds=[bind])
    c["Mounts"] = []
    found = [f for f in m.audit_container(c) if f["rule"] == rule]
    assert found and found[0]["severity"] == sev


def test_safe_bind_mounts():
    c = copy.deepcopy(HARDENED)
    c["Mounts"] = [
        {"Type": "bind", "Source": "/srv/app/config", "Destination": "/config", "RW": False},
        {"Type": "volume", "Source": "/var/lib/docker/volumes/x/_data", "Destination": "/data", "RW": True},
    ]
    assert m.audit_container(c) == []


@pytest.mark.parametrize(
    "user,flagged", [("", True), ("root", True), ("0", True), ("0:0", True), ("node", False), ("1000:1000", False)]
)
def test_root_user(user, flagged):
    c = copy.deepcopy(HARDENED)
    c["Config"]["User"] = user
    assert ("root-user" in rules(c)) is flagged


@pytest.mark.parametrize(
    "opts,rule",
    [
        (["seccomp:unconfined", "no-new-privileges:true"], "seccomp-unconfined"),
        (["apparmor=unconfined", "no-new-privileges"], "apparmor-unconfined"),
        (["label=disable", "no-new-privileges:true"], "selinux-disabled"),
        (["no-new-privileges:false"], "no-new-privileges"),
        ([], "no-new-privileges"),
    ],
)
def test_security_opts(opts, rule):
    assert rule in rules(variant(SecurityOpt=opts))


def test_limits_and_rootfs():
    found = rules(variant(Memory=0, PidsLimit=-1, ReadonlyRootfs=False))
    assert {"no-memory-limit", "no-pids-limit", "writable-rootfs"} <= found


def test_privileged_skips_cap_drop_noise():
    assert "cap-drop" not in rules(variant(Privileged=True, CapDrop=None))


def test_ports():
    assert "port-all-interfaces" in rules(variant(PortBindings={"80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "80"}]}))
    assert "port-all-interfaces" not in rules(
        variant(PortBindings={"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "80"}]})
    )


@pytest.mark.parametrize(
    "text",
    ["{}", "[1]", '{"Name": "x"}', "nope"],
)
def test_load_errors(text):
    with pytest.raises(ValueError):
        m.load(text)


def test_cli(tmp_path):
    r = run_script(SKILL, SCRIPT, str(D / "risky.json"), str(D / "hardened.json"), "--json")
    data = json.loads(r.stdout)
    assert r.returncode == 1 and data["containers"] == 2
    assert run_script(SKILL, SCRIPT, str(D / "hardened.json")).returncode == 0
    text = (D / "risky.json").read_text()
    r = run_script(SKILL, SCRIPT, "-", "--min-severity", "critical", stdin=text)
    assert r.returncode == 1 and "LOW" not in r.stdout and "CRITICAL" in r.stdout
    r = run_script(
        SKILL,
        SCRIPT,
        "-",
        "--fail-on",
        "critical",
        "--ignore",
        "privileged",
        "--ignore",
        "docker-socket",
        "--ignore",
        "cap-add",
        stdin=text,
    )
    assert r.returncode == 0
    assert run_script(SKILL, SCRIPT, str(tmp_path / "missing.json")).returncode == 2
    assert run_script(SKILL, SCRIPT, "-", stdin="[]").returncode == 0


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0
