import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from distributor_order_sim.cli import main

ROOT = Path(__file__).resolve().parent.parent


def test_list(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "example-wholesale" in out and "price_changed" in out and "SIM-MAG-15" in out and "demo-" in out


def test_run_passes_and_writes_reports(tmp_path, capsys):
    j, m = tmp_path / "r.json", tmp_path / "r.md"
    assert main(["run", "--protocol", "rest", "--case", "success", "--json", str(j), "--markdown", str(m)]) == 0
    assert "2 passed, 0 failed" in capsys.readouterr().out
    assert json.loads(j.read_text())["failed"] == 0
    assert m.read_text().startswith("# Order-sim results")


def test_run_exits_1_for_a_failing_client(capsys):
    code = main(["run", "--client", str(ROOT / "examples" / "naive_client.py") + ":make_client", "--protocol", "rest"])
    out = capsys.readouterr().out
    assert code == 1 and "FAIL" in out and "ordered twice" in out


def test_run_exits_2_for_a_bad_client_spec(capsys):
    assert main(["run", "--client", "nonsense"]) == 2
    assert "error:" in capsys.readouterr().err


def test_demo(capsys):
    assert main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "SIMTRK" in out and "0 failed" in out


def test_serve_runs_as_a_real_process():
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "distributor_order_sim", "serve", "--port", "18787"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        line = proc.stdout.readline()
        assert "listening on http://127.0.0.1:18787" in line
        for _ in range(50):
            try:
                req = urllib.request.Request(
                    "http://127.0.0.1:18787/v1/login",
                    data=b'{"account":"DEMO-0001","api_key":"demo-1"}',
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=1) as r:  # noqa: S310
                    assert json.loads(r.read())["token"]
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("server never answered")
    finally:
        proc.terminate()
        proc.wait(timeout=5)
