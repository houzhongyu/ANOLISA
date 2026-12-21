"""Regression tests for UTF-8 BOM and corrupt CSV handling in resource_report."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SINGLE_RUN_DIR = Path(__file__).parents[1] / "single_run"
sys.path.insert(0, str(SINGLE_RUN_DIR))

import resource_report


def _seed_valid_run(run_dir: Path, metrics_bytes: bytes) -> None:
    (run_dir / "agents").mkdir(parents=True, exist_ok=True)
    records = {
        "worker-result.json": {
            "status": "complete",
            "returncode": 0,
            "trace_survived": True,
            "host_memory_mib": 1000,
            "logical_cpus": 8,
        },
        "agents/start.json": {"start": 10, "end": 12},
        "agent-summary.json": {"passed": True},
        "report.json": {
            "sent": 1,
            "completeness_ratio": 1,
            "token_accuracy": 1,
            "conflicts": 0,
        },
    }
    for rel_path, record in records.items():
        (run_dir / rel_path).write_text(json.dumps(record), encoding="utf-8")
    (run_dir / "metrics.csv").write_bytes(metrics_bytes)


def _bom_metrics_bytes(cpu: float = 20.0, rss: float = 250.0) -> bytes:
    csv_text = (
        "monotonic_timestamp,cpu_interval_seconds,cpu_pct,rss_mb,process_alive\n"
        f"10,,,{rss},1\n"
        f"11,1,{cpu},{rss},1\n"
        f"12,1,{cpu},{rss},1\n"
    )
    return csv_text.encode("utf-8-sig")


def test_summarize_strips_utf8_bom_on_first_metrics_column(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    _seed_valid_run(run_dir, _bom_metrics_bytes(cpu=20.0, rss=250.0))

    summary = resource_report.summarize(run_dir, {})

    assert summary["valid"] is True
    assert summary["resource_error"] is None
    assert summary["rss_average_mib"] == pytest.approx(250.0)
    assert summary["cpu_average_pct"] == pytest.approx(20.0)


def test_report_reads_bom_metrics_and_utf8_error_under_c_locale(tmp_path: Path) -> None:
    output = tmp_path / "out"
    _seed_valid_run(output / "before", _bom_metrics_bytes(cpu=30.0, rss=400.0))
    _seed_valid_run(output / "after", _bom_metrics_bytes(cpu=20.0, rss=250.0))
    env = dict(os.environ, LC_ALL="C", PYTHONCOERCECLOCALE="0", PYTHONUTF8="0")
    code = (
        f"import json, sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(SINGLE_RUN_DIR)!r}); "
        f"import resource_report; "
        f"ok = resource_report.report(Path({str(output)!r}), {{'before': {{}}, 'after': {{}}}}); "
        f"summary = json.loads((Path({str(output)!r}) / 'resource-summary.json').read_text(encoding='utf-8')); "
        f"print(json.dumps({{'ok': ok, 'valid': summary['valid'], 'rss': summary['runs']['after']['rss_average_mib'], 'cpu': summary['runs']['after']['cpu_average_pct']}}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.splitlines()[-1])
    assert payload["ok"] is True
    assert payload["valid"] is True
    assert payload["rss"] == pytest.approx(250.0)
    assert payload["cpu"] == pytest.approx(20.0)


def test_corrupt_metrics_csv_fails_closed_without_crashing_report(
    tmp_path: Path,
) -> None:
    output = tmp_path / "out"
    _seed_valid_run(output / "before", _bom_metrics_bytes(cpu=30.0, rss=400.0))
    _seed_valid_run(output / "after", b"\xff\xfe\x00invalid-utf8")

    summary = resource_report.summarize(output / "after", {})
    assert summary["valid"] is False
    assert summary["resource_error"] == "unreadable or malformed metrics.csv"

    valid = resource_report.report(output, {"before": {}, "after": {}})
    assert valid is False
    assert (output / "resource-report.txt").is_file()
    saved = json.loads((output / "resource-summary.json").read_text(encoding="utf-8"))
    assert saved["valid"] is False
    assert saved["comparison"] == {}
    assert saved["runs"]["after"]["resource_error"] == "unreadable or malformed metrics.csv"


def test_unreadable_metrics_csv_directory_fails_closed(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    _seed_valid_run(run_dir, _bom_metrics_bytes())
    metrics_path = run_dir / "metrics.csv"
    metrics_path.unlink()
    metrics_path.mkdir()

    summary = resource_report.summarize(run_dir, {})
    assert summary["valid"] is False
    assert summary["resource_error"] == "unreadable or malformed metrics.csv"
