"""P6.8 gate check (architect loop-6 A1/A2): accepts a genuine harness-written sandboxed run, rejects incomplete,
unsandboxed or fabricated ones; replay works on a hard-suite run (A3)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from skillmatchup import cli, gate
from skillmatchup.evals import harness, runners
from skillmatchup.evals.hard_tasks import HARD_TASKS, PHASE6_IDS
from tests.conftest import make_skill


class Stub:
    name = "claude-cli"

    def __init__(self, mode: str = "sandbox") -> None:
        self.mode = mode

    def run(self, prompt: str, skill_dir: Path | None, workdir: Path) -> runners.RunOutcome:
        task = next(t for t in HARD_TASKS if t.prompt == prompt)
        task.solve(workdir)
        return runners.RunOutcome("ok", 1.5, 1234, 0.01, {"mode": self.mode, "type": "result",
                                                          "usage": {"input_tokens": 1000, "output_tokens": 234}})


P6 = [t for t in HARD_TASKS if t.id in PHASE6_IDS]


def _run(root: Path, *, skills: int = 2, trials: int = 3, mode: str = "sandbox", report: bool = True,
         name: str = "phase6-test", suite: list | None = None, model: str = "sonnet") -> Path:  # type: ignore[type-arg]
    d = root / gate.HARD_RUNS / name
    cs = [harness.Contestant(f"s{i}", make_skill(root / "skills", f"s{i}"), "https://github.com/x/y")
          for i in range(skills)]
    harness.run_matrix(cs, Stub(mode), d, trials=trials, workers=1, tasks=suite or P6)  # type: ignore[arg-type]
    meta = json.loads((d / "meta.json").read_text())
    meta["model"] = model
    (d / "meta.json").write_text(json.dumps(meta))
    if report and skills > 1:  # the real report builder, as `skillmatchup eval report` writes it
        import datetime as dt

        from skillmatchup import report as reportmod
        r = reportmod.build(d, "excel", {}, "s0", dt.date(2026, 12, 20))
        (d / "report.json").write_text(json.dumps(r, indent=1, default=str))
    return d


def test_genuine_sandboxed_run_is_accepted(tmp_path: Path) -> None:
    _run(tmp_path)
    c = gate.live_separation(tmp_path)
    assert c.ok is True, c.detail


@pytest.mark.parametrize("bad", ["unsandboxed", "two_trials", "one_skill", "missing_agent", "no_report",
                                 "replace_on_tie", "no_model", "no_output", "tampered_ratio", "empty_decisions",
                                 "agent_without_usage"])
def test_incomplete_or_unsandboxed_runs_are_rejected(tmp_path: Path, bad: str) -> None:
    d = _run(tmp_path, mode="trusted-unsandboxed" if bad == "unsandboxed" else "sandbox",
             trials=2 if bad == "two_trials" else 3, skills=1 if bad == "one_skill" else 2,
             report=bad != "no_report")
    if bad == "missing_agent":
        (d / "s1" / HARD_TASKS[0].id / "t2" / "agent.json").unlink()
    if bad == "replace_on_tie":
        rep = json.loads((d / "report.json").read_text())
        rep["decisions"][0]["decision"] = "REPLACE"
        (d / "report.json").write_text(json.dumps(rep))
    if bad == "no_output":  # fabricated: no recorded workbook behind an ok run
        (d / "s1" / HARD_TASKS[2].id / "t1" / "out.xlsx").unlink()
    if bad == "tampered_ratio":
        recs = json.loads((d / "results.json").read_text())
        recs[0]["ratio"] = 0.5
        (d / "results.json").write_text(json.dumps(recs))
    if bad == "empty_decisions":
        rep = json.loads((d / "report.json").read_text())
        rep["decisions"] = []
        (d / "report.json").write_text(json.dumps(rep))
    if bad == "agent_without_usage":
        (d / "s0" / HARD_TASKS[1].id / "t3" / "agent.json").write_text(json.dumps({"mode": "sandbox"}))
    if bad == "no_model":
        meta = json.loads((d / "meta.json").read_text())
        meta.pop("model")
        (d / "meta.json").write_text(json.dumps(meta))
    assert gate.live_separation(tmp_path).ok is False


def test_fabricated_layout_is_rejected(tmp_path: Path) -> None:
    """A hand-written results.json with agent.json files in a made-up layout does not pass."""
    d = _run(tmp_path)
    for p in d.rglob("t*"):
        if p.is_dir() and p.name.startswith("t") and p.name[1:].isdigit():
            shutil.move(str(p), str(p.with_name("trial" + p.name[1:])))
    assert gate.live_separation(tmp_path).ok is False


def test_replay_of_hard_suite_run(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    d = _run(tmp_path)
    assert cli.main(["eval", "replay", "--run-dir", str(d)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"s0": 1.0, "s1": 1.0}


def test_summary_has_per_task_variance_tokens_seconds(tmp_path: Path) -> None:
    """Loop-6 QA Q9: P6.8 asks for per-task variance, tokens and seconds."""
    d = _run(tmp_path)
    summ = harness.summarise(json.loads((d / "results.json").read_text()), P6)
    pt = summ["s0"]["per_task"][HARD_TASKS[0].id]
    assert {"sd", "tokens_mean", "tokens_sd", "seconds_mean", "seconds_sd"} <= set(pt) and pt["tokens_mean"] == 1234


def _p7(root: Path) -> object:
    return gate.live_separation(root, prefix="phase7-", suite=tuple(t.id for t in HARD_TASKS), model="haiku",
                                same_skills_as="phase6-test", label="P7.2")


def test_phase7_run_full_suite_same_skills_weaker_model(tmp_path: Path) -> None:
    """P7.2: a phase7-* run of the SAME skills (tree hashes of the phase-6 run) x the full hard suite with haiku."""
    _run(tmp_path)
    _run(tmp_path, name="phase7-test", suite=list(HARD_TASKS), model="haiku")
    c = _p7(tmp_path)
    assert c.ok is True, c.detail  # type: ignore[attr-defined]


@pytest.mark.parametrize("bad", ["phase6_suite_only", "sonnet", "other_skills"])
def test_phase7_run_rejects_partial_suite_other_model_or_skills(tmp_path: Path, bad: str) -> None:
    _run(tmp_path)
    d = _run(tmp_path, name="phase7-test", suite=P6 if bad == "phase6_suite_only" else list(HARD_TASKS),
             model="sonnet" if bad == "sonnet" else "haiku")
    if bad == "other_skills":
        meta = json.loads((d / "meta.json").read_text())
        meta["contestants"][1]["tree_hash"] = "0" * 64
        (d / "meta.json").write_text(json.dumps(meta))
    assert _p7(tmp_path).ok is False  # type: ignore[attr-defined]


def test_phase6_check_still_uses_its_frozen_six_tasks(tmp_path: Path) -> None:
    """Adding H07+ must not change what P6.8 accepts: a phase6-* run of the full 12-task suite is not the
    frozen phase-6 suite."""
    _run(tmp_path, suite=list(HARD_TASKS))
    assert gate.live_separation(tmp_path).ok is False
    assert len(PHASE6_IDS) == 6 and PHASE6_IDS[0] == "H01_insert_rows_refs" and PHASE6_IDS[-1].startswith("H06")
