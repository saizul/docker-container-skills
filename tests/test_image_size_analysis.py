import json

import pytest

from conftest import FIXTURES, load_script, run_script

SKILL = "image-size-analysis"
SCRIPT = "analyze_layers.py"
m = load_script(SKILL, SCRIPT)
D = FIXTURES / "image-size"


def report(name, **kw):
    return m.analyze(m.load((D / name).read_text()), **kw)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("0B", 0),
        ("1.5kB", 1500),
        ("77.8MB", 77_800_000),
        ("1.2GB", 1_200_000_000),
        ("12 MB", 12_000_000),
        ("1MiB", 1_048_576),
        (12345, 12345),
        ("12345", 12345),
        (None, 0),
    ],
)
def test_parse_size(value, expected):
    assert m.parse_size(value) == expected


@pytest.mark.parametrize("bad", ["huge", "12XB", "1..2MB"])
def test_parse_size_errors(bad):
    with pytest.raises(ValueError):
        m.parse_size(bad)


def test_history_is_reordered_oldest_first():
    model = m.load((D / "history-node.jsonl").read_text())
    assert model["source"] == "docker-history"
    assert model["layers"][0]["command"].startswith("ADD file:")
    assert model["layers"][-1]["command"].startswith("CMD")


def test_history_ranking_and_percent():
    r = report("history-node.jsonl")
    top = r["top_layers"][0]
    assert top["command"].startswith("RUN chown -R") and top["size"] == 412_000_000
    assert r["total_size"] == 1_162_000_000
    assert r["empty_layers"] == 4
    assert abs(sum(x["percent"] for x in r["top_layers"]) - 100) < 0.5


def test_history_findings():
    ids = {f["id"] for f in report("history-node.jsonl")["findings"]}
    assert {
        "chown.duplicate",
        "node_modules.layer",
        "apt.layer",
        "build.in-runtime",
        "copy.context",
        "rm.separate-layer",
    } <= ids


def test_findings_sorted_by_severity():
    sev = [f["severity"] for f in report("history-node.jsonl")["findings"]]
    order = [m.SEVERITIES.index(s) for s in sev]
    assert order == sorted(order, reverse=True)


def test_small_image_has_no_findings():
    r = report("history-small.json")
    assert r["findings"] == [] and r["layer_count"] == 3


def test_budget():
    assert report("history-small.json", budget=5_000_000)["budget_exceeded"] is True
    assert report("history-small.json", budget=50_000_000)["budget_exceeded"] is False


def test_dive_input():
    r = report("dive.json")
    assert r["source"] == "dive" and r["efficiency"] == 0.81
    assert r["wasted_bytes"] == 61_000_000
    assert r["duplicated_files"][0]["file"].endswith("wheels.bin")
    ids = {f["id"] for f in r["findings"]}
    assert {"pip.layer", "dive.wasted", "rm.separate-layer"} <= ids


def test_heavy_base_hint():
    rows = [
        {"CreatedBy": 'CMD ["x"]', "Size": "0B"},
        {"CreatedBy": "COPY app /app # buildkit", "Size": "50MB"},
        {"CreatedBy": "/bin/sh -c #(nop) ADD file:abc in / ", "Size": "900MB"},
    ]
    r = m.analyze(m.load("\n".join(json.dumps(x) for x in rows)))
    assert "base.heavy" in {f["id"] for f in r["findings"]}


def test_small_layers_do_not_trigger_hints():
    rows = [{"CreatedBy": "RUN /bin/sh -c apt-get install -y curl # buildkit", "Size": "2MB"}]
    assert m.analyze(m.load(json.dumps(rows)))["findings"] == []


@pytest.mark.parametrize(
    "raw,clean",
    [
        ('/bin/sh -c #(nop)  CMD ["bash"]', 'CMD ["bash"]'),
        ("/bin/sh -c apt-get update", "RUN apt-get update"),
        ("RUN /bin/sh -c npm ci # buildkit", "RUN npm ci"),
        ("#(nop) ADD file:x in / ", "ADD file:x in /"),
        ("COPY . /app # buildkit", "COPY . /app"),
    ],
)
def test_clean_command(raw, clean):
    assert m.clean_command(raw) == clean


@pytest.mark.parametrize(
    "text",
    ["", "not json", '{"foo": 1}', "[1, 2]", '[{"Name": "x"}]'],
)
def test_load_errors(text):
    with pytest.raises(ValueError):
        m.load(text)


def test_human():
    assert m.human(0) == "0B"
    assert m.human(1_500_000) == "1.5MB"
    assert m.human(2_000_000_000) == "2.0GB"


def test_cli_text_and_json():
    r = run_script(SKILL, SCRIPT, str(D / "history-node.jsonl"))
    assert r.returncode == 0 and "heaviest layers" in r.stdout and "chown.duplicate" in r.stdout
    r = run_script(SKILL, SCRIPT, str(D / "dive.json"), "--json")
    assert json.loads(r.stdout)["source"] == "dive"


def test_cli_stdin_budget_and_fail_on():
    text = (D / "history-node.jsonl").read_text()
    assert run_script(SKILL, SCRIPT, "-", "--budget", "300MB", stdin=text).returncode == 1
    assert run_script(SKILL, SCRIPT, "-", "--budget", "2GB", stdin=text).returncode == 0
    assert run_script(SKILL, SCRIPT, "-", "--fail-on", "high", stdin=text).returncode == 1
    small = (D / "history-small.json").read_text()
    assert run_script(SKILL, SCRIPT, "-", "--fail-on", "info", stdin=small).returncode == 0


def test_cli_errors(tmp_path):
    assert run_script(SKILL, SCRIPT, str(tmp_path / "missing.json")).returncode == 2
    assert run_script(SKILL, SCRIPT, "-", stdin="garbage").returncode == 2
    assert run_script(SKILL, SCRIPT, str(D / "dive.json"), "--budget", "lots").returncode == 2


def test_help():
    assert run_script(SKILL, SCRIPT, "--help").returncode == 0
