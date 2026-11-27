import json

import pytest

from conftest import FIXTURES, load_script, run_script

SKILL = "healthchecks-and-signals"
SCRIPT = "signal_check.py"
m = load_script(SKILL, SCRIPT)
D = FIXTURES / "signals"


def rules(text, context=None):
    return {f["rule"] for f in m.check(text, context)}


def test_bad_fixture():
    found = rules((D / "bad" / "Dockerfile").read_text(), str(D / "bad"))
    assert {
        "signal.entrypoint-no-exec",
        "health.tool-missing",
        "health.curl-no-fail",
        "signal.npm-start",
        "health.no-timeout",
        "health.no-start-period",
        "signal.no-init",
    } <= found


def test_good_fixture_clean():
    assert m.check((D / "good" / "Dockerfile").read_text(), str(D / "good")) == []


def test_nginx_fixture():
    found = rules((D / "nginx.Dockerfile").read_text())
    assert {"signal.shell-form", "signal.stopsignal", "health.missing"} <= found


def test_official_nginx_has_stopsignal():
    text = (
        'FROM nginx:1.27\nHEALTHCHECK --timeout=3s --start-period=5s CMD ["true"]\nCMD ["nginx", "-g", "daemon off;"]\n'
    )
    assert "signal.stopsignal" not in rules(text)


def test_stopsignal_set():
    text = 'FROM debian:12\nSTOPSIGNAL SIGQUIT\nCMD ["nginx", "-g", "daemon off;"]\n'
    assert "signal.stopsignal" not in rules(text)


@pytest.mark.parametrize(
    "cmd,flagged",
    [
        ('CMD ["sh", "-c", "myapp --port $PORT"]', True),
        ('CMD ["sh", "-c", "exec myapp --port $PORT"]', False),
        ('CMD ["/bin/bash", "-c", "run.sh"]', True),
    ],
)
def test_sh_c(cmd, flagged):
    assert ("signal.sh-c" in rules(f"FROM a:1\n{cmd}\n")) is flagged


@pytest.mark.parametrize(
    "cmd",
    [
        'CMD ["npm", "start"]',
        'CMD ["yarn", "start"]',
        'CMD ["pnpm", "run", "serve"]',
        'CMD ["npm", "run", "start:prod"]',
    ],
)
def test_npm_start(cmd):
    assert "signal.npm-start" in rules(f"FROM node:22\n{cmd}\n")


def test_shell_form_entrypoint_and_cmd():
    found = m.check("FROM a:1\nENTRYPOINT /app/run\nCMD --serve\n")
    shell = [f for f in found if f["rule"] == "signal.shell-form"]
    assert len(shell) == 2 and all(f["severity"] == "high" for f in shell)


def test_init_detected():
    assert "signal.no-init" not in rules('FROM node:22\nENTRYPOINT ["tini", "--"]\nCMD ["node", "x.js"]\n')
    assert "signal.no-init" not in rules(
        'FROM node:22\nENTRYPOINT ["/usr/bin/dumb-init", "--"]\nCMD ["node", "x.js"]\n'
    )
    assert "signal.no-init" in rules('FROM node:22\nCMD ["node", "x.js"]\n')


def test_static_binary_does_not_need_init():
    assert "signal.no-init" not in rules('FROM scratch\nENTRYPOINT ["/app"]\n')


def test_entrypoint_script_with_exec(tmp_path):
    (tmp_path / "entrypoint.sh").write_text('#!/bin/sh\nset -e\n# comment\nexec "$@"\n')
    text = 'FROM a:1\nCOPY entrypoint.sh /\nENTRYPOINT ["/entrypoint.sh"]\nCMD ["app"]\n'
    assert "signal.entrypoint-no-exec" not in rules(text, str(tmp_path))


def test_entrypoint_script_without_exec(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "start.sh").write_text("#!/bin/sh\npython app.py\n")
    text = 'FROM a:1\nENTRYPOINT ["/scripts/start.sh"]\n'
    found = m.check(text, str(tmp_path))
    hit = [f for f in found if f["rule"] == "signal.entrypoint-no-exec"]
    assert hit and "python app.py" in hit[0]["message"]


def test_missing_entrypoint_script_is_skipped(tmp_path):
    assert "signal.entrypoint-no-exec" not in rules('FROM a:1\nENTRYPOINT ["/x/run.sh"]\n', str(tmp_path))


@pytest.mark.parametrize(
    "base,check,flagged",
    [
        ("gcr.io/distroless/nodejs22-debian12", "CMD curl -f http://127.0.0.1/ || exit 1", True),
        ("node:22-alpine", "CMD wget -qO- http://127.0.0.1/ || exit 1", False),
        ("node:22-bookworm-slim", "CMD curl -f http://127.0.0.1/", True),
        ("node:22-bookworm", "CMD curl -f http://127.0.0.1/", False),
        ("python:3.12-slim", 'CMD ["python", "-c", "print(1)"]', False),
    ],
)
def test_health_tool_missing(base, check, flagged):
    text = f'FROM {base}\nHEALTHCHECK --timeout=3s --start-period=5s {check}\nCMD ["x"]\n'
    assert ("health.tool-missing" in rules(text)) is flagged


def test_health_tool_installed_in_slim():
    text = (
        "FROM debian:12-slim\nRUN apt-get update && apt-get install -y --no-install-recommends curl\n"
        'HEALTHCHECK --timeout=3s --start-period=5s CMD curl -f http://localhost/\nCMD ["x"]\n'
    )
    assert "health.tool-missing" not in rules(text)


def test_health_none():
    assert "health.disabled" in rules('FROM a:1\nHEALTHCHECK NONE\nCMD ["x"]\n')


def test_healthcheck_continuation_parsed():
    text = 'FROM a:1\nHEALTHCHECK --interval=10s \\\n  --timeout=2s --start-period=5s \\\n  CMD ["/app", "health"]\nCMD ["/app"]\n'
    assert not {r for r in rules(text) if r.startswith("health.")}


def test_only_final_stage_counts():
    text = 'FROM a:1 AS build\nHEALTHCHECK CMD x\nFROM scratch\nENTRYPOINT ["/app"]\n'
    assert "health.missing" in rules(text)


def test_cli(tmp_path):
    r = run_script(SKILL, SCRIPT, str(D / "bad" / "Dockerfile"), "--json")
    data = json.loads(r.stdout)
    assert r.returncode == 1 and data["failing"] >= 4
    assert run_script(SKILL, SCRIPT, str(D / "good" / "Dockerfile")).returncode == 0
    assert run_script(SKILL, SCRIPT, str(D / "nginx.Dockerfile"), "--fail-on", "high").returncode == 1
    r = run_script(SKILL, SCRIPT, "-", "--fail-on", "high", stdin='FROM scratch\nENTRYPOINT ["/app"]\n')
    assert r.returncode == 0 and "health.missing" in r.stdout
    assert run_script(SKILL, SCRIPT, str(tmp_path / "missing")).returncode == 2


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0
