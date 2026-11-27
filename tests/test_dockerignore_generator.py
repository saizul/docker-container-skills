import json

import pytest

from conftest import load_script, run_script

SKILL = "dockerignore-generator"
SCRIPT = "gen_dockerignore.py"
m = load_script(SKILL, SCRIPT)


def make_project(root, files):
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return root


@pytest.mark.parametrize(
    "marker,expected",
    [
        ("package.json", "node"),
        ("pyproject.toml", "python"),
        ("requirements.txt", "python"),
        ("go.mod", "go"),
        ("pom.xml", "java"),
        ("build.gradle.kts", "java"),
        ("Gemfile", "ruby"),
        ("composer.json", "php"),
        ("Cargo.toml", "rust"),
        ("App.csproj", "dotnet"),
    ],
)
def test_detect(tmp_path, marker, expected):
    (tmp_path / marker).write_text("")
    assert m.detect(str(tmp_path)) == [expected]


def test_detect_multiple_and_none(tmp_path):
    assert m.detect(str(tmp_path)) == []
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "requirements.txt").write_text("")
    assert m.detect(str(tmp_path)) == ["node", "python"]


def test_generate_contains_secrets_and_type_lines():
    text = m.generate(["node", "python"])
    for line in ("**/.env", "!**/.env.example", ".git", "**/node_modules", "**/__pycache__", "**/*.pem"):
        assert line in text.splitlines()
    assert text.count("\n**/node_modules\n") == 1


def test_generate_no_duplicates_between_types():
    lines = [ln for ln in m.generate(["node", "php"]).splitlines() if ln and not ln.startswith("#")]
    assert len(lines) == len(set(lines))


@pytest.mark.parametrize(
    "pattern,path,matches",
    [
        ("node_modules", "node_modules", True),
        ("node_modules", "node_modules/x/y.js", True),
        ("node_modules", "pkg/node_modules/x.js", False),
        ("**/node_modules", "pkg/node_modules/x.js", True),
        ("**/node_modules", "node_modules/x.js", True),
        ("*.log", "app.log", True),
        ("*.log", "logs/app.log", False),
        ("**/*.log", "logs/deep/app.log", True),
        ("/build", "build/out.js", True),
        ("./dist", "dist/a", True),
        ("?.txt", "a.txt", True),
        ("?.txt", "ab.txt", False),
        ("[ab].txt", "b.txt", True),
        ("[!ab].txt", "c.txt", True),
        ("[!ab].txt", "a.txt", False),
        ("logs/*", "logs/a/b", True),
        ("logs/*", "logs", False),
        ("docs/**/*.md", "docs/a/b/c.md", True),
        ("docs/**/*.md", "docs/c.md", True),
    ],
)
def test_pattern_matching(pattern, path, matches):
    rules = m.compile_patterns(pattern)
    assert m.is_excluded(path, rules) is matches


def test_exceptions_last_match_wins():
    rules = m.compile_patterns("*.md\n!README.md\n")
    assert m.is_excluded("CHANGELOG.md", rules) is True
    assert m.is_excluded("README.md", rules) is False
    rules = m.compile_patterns("!README.md\n*.md\n")
    assert m.is_excluded("README.md", rules) is True


def test_exception_inside_excluded_dir():
    rules = m.compile_patterns("config\n!config/defaults.yaml\n")
    assert m.is_excluded("config/secret.yaml", rules) is True
    assert m.is_excluded("config/defaults.yaml", rules) is False


def test_comments_and_blank_lines_ignored():
    rules = m.compile_patterns("# comment\n\n  \n.git\n")
    assert len(rules) == 1


@pytest.mark.parametrize(
    "name,secret",
    [
        (".env", True),
        (".env.production", True),
        (".env.example", False),
        ("server.pem", True),
        ("tls.key", True),
        ("id_rsa", True),
        ("id_rsa.pub", False),
        ("id_ed25519", True),
        (".npmrc", True),
        ("credentials.json", True),
        ("service-account-prod.json", True),
        ("terraform.tfstate", True),
        ("prod.tfvars", True),
        ("keystore.jks", True),
        ("package.json", False),
        ("app.py", False),
    ],
)
def test_is_secret(name, secret):
    assert m.is_secret(name) is secret


def test_check_without_dockerignore(tmp_path):
    make_project(
        tmp_path,
        {
            "package.json": "{}",
            ".env": "X=1",
            "src/app.js": "",
            "node_modules/a/index.js": "x" * 100,
            ".git/HEAD": "ref",
            ".aws/config": "",
            "deploy/server.pem": "",
        },
    )
    r = m.check(str(tmp_path), None)
    paths = {s["path"] for s in r["secrets"]}
    assert {".env", ".aws/", "deploy/server.pem"} <= paths
    heavy = {d["name"] for d in r["included_heavy_dirs"]}
    assert {"node_modules", ".git"} <= heavy
    assert r["dockerignore"] is False


def test_check_with_generated_dockerignore_is_clean(tmp_path):
    make_project(
        tmp_path,
        {
            "package.json": "{}",
            ".env": "X=1",
            ".env.example": "X=",
            "src/app.js": "console.log(1)",
            "sub/pkg/.env.local": "",
            "node_modules/a/index.js": "",
            ".git/HEAD": "",
            ".aws/credentials": "",
            "certs/server.key": "",
        },
    )
    r = m.check(str(tmp_path), m.generate(["node"]))
    assert r["secrets"] == [] and r["included_heavy_dirs"] == []
    assert r["context_files"] == 3  # package.json, .env.example, src/app.js


def test_check_reports_large_paths(tmp_path):
    make_project(tmp_path, {"data/big.bin": "x" * 2000, "app.py": ""})
    r = m.check(str(tmp_path), None, large_dir_bytes=1000)
    assert r["large_paths"][0]["path"] == "data"


def test_check_never_reads_contents(tmp_path):
    fake = "sk_" + "live_" + "notreal" * 3
    make_project(tmp_path, {".env": f"STRIPE={fake}"})
    out = run_script(SKILL, SCRIPT, "--check", str(tmp_path), "--json")
    assert fake not in out.stdout and out.returncode == 1


def test_cli_dry_run_prints_and_does_not_write(tmp_path):
    (tmp_path / "go.mod").write_text("module x")
    r = run_script(SKILL, SCRIPT, str(tmp_path))
    assert r.returncode == 0 and "# go" in r.stdout
    assert not (tmp_path / ".dockerignore").exists()
    j = json.loads(run_script(SKILL, SCRIPT, str(tmp_path), "--json").stdout)
    assert j["types"] == ["go"] and "vendor" in j["content"]


def test_cli_write_refuses_overwrite_then_merges(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    assert run_script(SKILL, SCRIPT, str(tmp_path), "--write").returncode == 0
    target = tmp_path / ".dockerignore"
    assert "**/node_modules" in target.read_text()
    assert run_script(SKILL, SCRIPT, str(tmp_path), "--write").returncode == 2
    target.write_text(".git\ncustom-thing\n")
    r = run_script(SKILL, SCRIPT, str(tmp_path), "--write", "--merge", "--json")
    assert r.returncode == 0
    text = target.read_text()
    assert text.startswith(".git\ncustom-thing\n") and text.count("\n.git\n") == 0
    assert "**/node_modules" in text and json.loads(r.stdout)["lines_added"] > 10
    r = run_script(SKILL, SCRIPT, str(tmp_path), "--write", "--merge", "--json")
    assert json.loads(r.stdout)["lines_added"] == 0


def test_cli_force_overwrites(tmp_path):
    (tmp_path / ".dockerignore").write_text("old\n")
    assert run_script(SKILL, SCRIPT, str(tmp_path), "--write", "--force", "--type", "rust").returncode == 0
    assert "target" in (tmp_path / ".dockerignore").read_text()
    assert "old" not in (tmp_path / ".dockerignore").read_text()


def test_cli_check_exit_codes(tmp_path):
    (tmp_path / "app.py").write_text("")
    assert run_script(SKILL, SCRIPT, "--check", str(tmp_path)).returncode == 0
    (tmp_path / "id_rsa").write_text("")
    r = run_script(SKILL, SCRIPT, "--check", str(tmp_path))
    assert r.returncode == 1 and "id_rsa" in r.stdout
    alt = tmp_path / "alt.ignore"
    alt.write_text("id_rsa\nalt.ignore\n")
    assert run_script(SKILL, SCRIPT, "--check", str(tmp_path), "--ignore-file", str(alt)).returncode == 0


def test_cli_errors(tmp_path):
    assert run_script(SKILL, SCRIPT, str(tmp_path / "missing")).returncode == 2
    assert run_script(SKILL, SCRIPT, str(tmp_path), "--type", "cobol").returncode == 2


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0
