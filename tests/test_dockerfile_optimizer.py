import json

import pytest

from conftest import FIXTURES, load_script, run_script

SKILL = "dockerfile-optimizer"
SCRIPT = "lint_dockerfile.py"
m = load_script(SKILL, SCRIPT)
DF = FIXTURES / "dockerfiles"


def rules(text, **kw):
    return {f["rule"] for f in m.lint(text, **kw)}


def test_bad_fixture_finds_everything():
    found = rules((DF / "bad-python" / "Dockerfile").read_text(), dockerfile_dir=str(DF / "bad-python"))
    expected = {
        "base.latest",
        "maintainer.deprecated",
        "secret.arg",
        "secret.env",
        "order.copy-before-deps",
        "apt.update-alone",
        "apt.no-install-recommends",
        "apt.no-cleanup",
        "pip.no-cache-dir",
        "run.cd",
        "run.pipefail",
        "add.local",
        "run.chown-after-copy",
        "cmd.shell-form",
        "user.missing",
        "layers.many-run",
        "stage.single-with-build",
        "context.no-dockerignore",
    }
    assert expected <= found, expected - found


def test_good_fixture_is_clean():
    text = (DF / "good-node" / "Dockerfile").read_text()
    assert m.lint(text, dockerfile_dir=str(DF / "good-node")) == []


def test_heredoc_fixture_is_clean():
    assert m.lint((DF / "heredoc.Dockerfile").read_text()) == []


def test_secret_values_are_never_printed():
    r = run_script(SKILL, SCRIPT, str(DF / "bad-python" / "Dockerfile"), "--json")
    assert "changeme" not in r.stdout
    assert "DB_PASSWORD=<value hidden>" in r.stdout


@pytest.mark.parametrize(
    "image,rule",
    [
        ("python", "base.untagged"),
        ("python:latest", "base.latest"),
        ("ghcr.io/org/app:latest", "base.latest"),
        ("registry.example.com:5000/app", "base.untagged"),
    ],
)
def test_floating_base(image, rule):
    assert rule in rules(f"FROM {image}\nUSER app\n")


@pytest.mark.parametrize(
    "image",
    [
        "python:3.12-slim",
        "registry.example.com:5000/app:1.2",
        "node@sha256:" + "a" * 64,
        "scratch",
        "${BASE}",
    ],
)
def test_pinned_base_ok(image):
    found = rules(f"FROM {image}\nUSER app\n")
    assert not {"base.latest", "base.untagged"} & found


def test_arg_default_resolved_in_from():
    assert "base.latest" in rules("ARG TAG=latest\nFROM node:${TAG}\nUSER node\n")
    assert "base.latest" not in rules("ARG TAG=22\nFROM node:${TAG}\nUSER node\n")


def test_stage_reference_is_not_a_base_image():
    text = "FROM golang:1.23 AS build\nRUN go build -o /app .\nFROM build AS test\nRUN go test ./...\n"
    assert not {"base.untagged"} & rules(text)


def test_copy_order_manifest_first_is_ok():
    text = "FROM node:22\nWORKDIR /app\nCOPY package*.json ./\nRUN npm ci\nCOPY . .\nRUN npm run build\nUSER node\n"
    assert "order.copy-before-deps" not in rules(text)


@pytest.mark.parametrize(
    "install",
    [
        "npm ci",
        "npm install",
        "yarn install --frozen-lockfile",
        "pnpm install",
        "pip install -r requirements.txt",
        "poetry install",
        "uv sync --frozen",
        "go mod download",
        "bundle install",
        "composer install",
        "mvn -B dependency:go-offline",
        "dotnet restore",
    ],
)
def test_copy_order_detects_installs(install):
    text = f"FROM base:1\nCOPY . .\nRUN {install}\nUSER app\n"
    assert "order.copy-before-deps" in rules(text)


def test_copy_order_is_per_stage():
    text = "FROM a:1 AS one\nCOPY . .\nFROM b:1\nRUN npm ci\nUSER app\n"
    assert "order.copy-before-deps" not in rules(text)


def test_apt_good_single_layer():
    text = (
        "FROM debian:12\nRUN apt-get update && apt-get install -y --no-install-recommends curl "
        "&& rm -rf /var/lib/apt/lists/*\nUSER 1000\n"
    )
    assert not {r for r in rules(text) if r.startswith("apt.")}


def test_apt_cache_mount_counts_as_cleanup():
    text = (
        "FROM debian:12\nRUN --mount=type=cache,target=/var/lib/apt,sharing=locked "
        "apt-get update && apt-get install -y --no-install-recommends curl\nUSER 1000\n"
    )
    assert "apt.no-cleanup" not in rules(text)


def test_apt_upgrade():
    assert "apt.upgrade" in rules("FROM debian:12\nRUN apt-get update && apt-get -y upgrade\nUSER 1\n")


@pytest.mark.parametrize(
    "line,flagged",
    [
        ("RUN apk add curl", True),
        ("RUN apk add --no-cache curl", False),
        ("RUN --mount=type=cache,target=/var/cache/apk apk add curl", False),
    ],
)
def test_apk(line, flagged):
    assert ("apk.no-cache" in rules(f"FROM alpine:3.20\n{line}\nUSER 1\n")) is flagged


@pytest.mark.parametrize(
    "text,flagged",
    [
        ("FROM python:3.12\nRUN pip install flask\nUSER 1\n", True),
        ("FROM python:3.12\nRUN pip install --no-cache-dir flask\nUSER 1\n", False),
        ("FROM python:3.12\nENV PIP_NO_CACHE_DIR=1\nRUN pip install flask\nUSER 1\n", False),
        ("FROM python:3.12\nRUN --mount=type=cache,target=/root/.cache/pip pip install flask\nUSER 1\n", False),
        ("FROM python:3.12\nRUN uv pip install flask\nUSER 1\n", False),
    ],
)
def test_pip(text, flagged):
    assert ("pip.no-cache-dir" in rules(text)) is flagged


def test_npm_install_global_not_flagged():
    assert "npm.install" not in rules("FROM node:22\nRUN npm install -g pnpm\nUSER node\n")
    assert "npm.install" in rules("FROM node:22\nRUN npm install\nUSER node\n")


@pytest.mark.parametrize(
    "line,flagged",
    [
        ("ADD app.py /app/", True),
        ("ADD https://example.com/tool.tgz /opt/", False),
        ("ADD rootfs.tar.gz /", False),
        ("ADD --chown=1:1 src/ /app/", True),
        ("COPY app.py /app/", False),
    ],
)
def test_add(line, flagged):
    assert ("add.local" in rules(f"FROM a:1\n{line}\nUSER 1\n")) is flagged


@pytest.mark.parametrize(
    "text,rule",
    [
        ('FROM a:1\nCMD ["app"]\n', "user.missing"),
        ("FROM a:1\nUSER root\n", "user.root"),
        ("FROM a:1\nUSER 0:0\n", "user.root"),
    ],
)
def test_user_problems(text, rule):
    assert rule in rules(text)


@pytest.mark.parametrize(
    "text",
    [
        "FROM a:1\nUSER root\nRUN x\nUSER app\n",
        "FROM gcr.io/distroless/static-debian12:nonroot\nCOPY app /app\n",
        "FROM cgr.dev/chainguard/node:latest-dev\nUSER node\n",
        'FROM a:1 AS base\nUSER app\nFROM base\nCMD ["x"]\n',
    ],
)
def test_user_ok(text):
    assert not {"user.missing", "user.root"} & rules(text)


def test_user_only_checked_in_final_stage():
    text = "FROM a:1 AS build\nRUN make\nFROM b:1\nUSER 65532\n"
    assert not {"user.missing", "user.root"} & rules(text)


def test_many_run_threshold():
    text = "FROM a:1\n" + "RUN echo 1\n" * 3 + "USER 1\n"
    assert "layers.many-run" not in rules(text)
    assert "layers.many-run" in rules(text, max_run=3)


def test_pipefail():
    assert "run.pipefail" in rules("FROM a:1\nRUN curl -fsSL https://example.com/x | sh\nUSER 1\n")
    assert "run.pipefail" not in rules("FROM a:1\nRUN set -o pipefail && curl x | sh\nUSER 1\n")
    assert "run.pipefail" not in rules(
        'FROM a:1\nSHELL ["/bin/bash", "-o", "pipefail", "-c"]\nRUN curl x | sh\nUSER 1\n'
    )
    assert "run.pipefail" not in rules("FROM a:1\nRUN test -f x || exit 1\nUSER 1\n")


def test_sudo_and_cd():
    found = rules("FROM a:1\nRUN cd /src && make\nRUN sudo make install\nUSER 1\n")
    assert {"run.cd", "run.sudo"} <= found


def test_chown_needs_previous_copy():
    assert "run.chown-after-copy" not in rules("FROM a:1\nRUN chown -R app /data\nUSER app\n")
    assert "run.chown-after-copy" in rules("FROM a:1\nCOPY . /app\nRUN chown -R app /app\nUSER app\n")


@pytest.mark.parametrize(
    "line,rule",
    [
        ("ENV API_KEY=abc", "secret.env"),
        ("ENV GITHUB_TOKEN abc", "secret.env"),
        ("ENV A=1 STRIPE_SECRET=x", "secret.env"),
        ("ARG NPM_TOKEN", "secret.arg"),
    ],
)
def test_secrets(line, rule):
    assert rule in rules(f"FROM a:1\n{line}\nUSER 1\n")


def test_secret_file_variables_ok():
    assert not {"secret.env", "secret.arg"} & rules(
        "FROM a:1\nENV DB_PASSWORD_FILE=/run/secrets/db\nARG TOKEN_PATH=/x\nUSER 1\n"
    )


def test_shell_form_cmd_only_in_final_stage():
    assert "cmd.shell-form" in rules("FROM a:1\nUSER 1\nENTRYPOINT /app --serve\n")
    assert "cmd.shell-form" not in rules('FROM a:1 AS x\nCMD echo hi\nFROM b:1\nUSER 1\nCMD ["/app"]\n')


def test_single_stage_build_hint():
    assert "stage.single-with-build" in rules("FROM golang:1.23\nRUN go build -o /app .\nUSER 1\n")
    multi = "FROM golang:1.23 AS b\nRUN go build -o /app .\nFROM scratch\nCOPY --from=b /app /app\nUSER 1\n"
    assert "stage.single-with-build" not in rules(multi)


def test_dockerignore_check(tmp_path):
    assert "context.no-dockerignore" in rules("FROM a:1\nUSER 1\n", dockerfile_dir=str(tmp_path))
    (tmp_path / ".dockerignore").write_text(".git\n")
    assert "context.no-dockerignore" not in rules("FROM a:1\nUSER 1\n", dockerfile_dir=str(tmp_path))


def test_parser_continuations_and_comments():
    text = "FROM a:1\nRUN apt-get update \\\n  # a comment inside\n  && apt-get install -y curl\nUSER 1\n"
    ins = m.parse(text)
    assert [i.cmd for i in ins] == ["FROM", "RUN", "USER"]
    assert "apt-get install" in ins[1].args and ins[1].line == 2


def test_parser_escape_directive():
    text = "# escape=`\nFROM mcr.microsoft.com/windows/servercore:ltsc2022\nRUN dir `\n  c:\\\nUSER x\n"
    ins = m.parse(text)
    assert [i.cmd for i in ins] == ["FROM", "RUN", "USER"]


def test_parser_heredoc_body_attached():
    ins = m.parse((DF / "heredoc.Dockerfile").read_text())
    assert [i.cmd for i in ins] == ["FROM", "RUN", "USER", "ENTRYPOINT"]
    assert "rm -rf /var/lib/apt/lists" in ins[1].args


def test_cli_exit_codes_and_json(tmp_path):
    bad = run_script(SKILL, SCRIPT, str(DF / "bad-python" / "Dockerfile"), "--json")
    data = json.loads(bad.stdout)
    assert bad.returncode == 1 and data["failing"] > 0
    good = run_script(SKILL, SCRIPT, str(DF / "good-node" / "Dockerfile"))
    assert good.returncode == 0 and "no findings" in good.stdout
    hi = run_script(SKILL, SCRIPT, str(DF / "heredoc.Dockerfile"), "--fail-on", "high")
    assert hi.returncode == 0
    missing = run_script(SKILL, SCRIPT, str(tmp_path / "nope"))
    assert missing.returncode == 2


def test_cli_stdin_and_ignore():
    r = run_script(SKILL, SCRIPT, "-", "--ignore", "user.missing", "--fail-on", "low", stdin="FROM a:1\n")
    assert r.returncode == 0
    r = run_script(SKILL, SCRIPT, "-", stdin="FROM a:1\n")
    assert r.returncode == 1 and "user.missing" in r.stdout


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0
