"""smoke_diagram.py — local synthetic regression for the diagram pipeline.

Runs the full IR -> layout -> SVG/PNG/PDF -> read-back loop on the synthetic
fixture, plus negative probes (dangling relation, broken step sequence, missing
evidence). Never an evaluation of the three official cases.
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from diagram_ir import load_ir, save_ir

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
EXAMPLE = ROOT / "examples/synthetic-apparatus/diagram-ir.json"


class Harness:
    def __init__(self, work):
        self.work = Path(work); self.steps = {}
    def run(self, name, args, expect=0):
        proc = subprocess.run([sys.executable] + [str(a) for a in args],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=240)
        self.steps[name] = {"actual_returncode": proc.returncode, "expected_returncode": expect,
                            "stdout": proc.stdout[-1000:], "stderr": proc.stderr[-1000:]}
        if proc.returncode != expect:
            raise RuntimeError(f"{name}: actual {proc.returncode} != {expect}\n{proc.stdout[-600:]}\n{proc.stderr[-400:]}")
        return proc


def write(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default=str(Path(tempfile.gettempdir()) / "diagram-smoke"))
    args = ap.parse_args()
    work = Path(args.work); work.mkdir(parents=True, exist_ok=True)
    h = Harness(work)
    try:
        ir = load_ir(EXAMPLE)

        # 1. validate
        h.run("validate_ir", [SCRIPTS / "plan_diagram.py", EXAMPLE, "--out", work / "layout.json"])
        layout = load_ir(work / "layout.json")
        assert layout["canvas"]["width_in"] > 0 and len(layout["entities"]) == 5

        # 2. render (SVG + PNG + PDF)
        outdir = work / "rendered"
        h.run("render", [SCRIPTS / "render_diagram.py", EXAMPLE, work / "layout.json",
                         "--outdir", outdir, "--prefix", "figure03", "--dpi", "150"])

        # 3. verify read-back
        vout = work / "verify.json"
        h.run("verify", [SCRIPTS / "verify_diagram.py", EXAMPLE,
                         "--svg", outdir / "figure03.svg",
                         "--png", outdir / "figure03.png",
                         "--pdf", outdir / "figure03.pdf",
                         "--layout", work / "layout.json", "--dpi", "150", "--out", vout])
        v = json.loads(vout.read_text(encoding="utf-8"))
        assert v["status"] == "pass", v.get("errors")

        # SVG contains embedded full IR + named layers
        svg_text = (outdir / "figure03.svg").read_text(encoding="utf-8")
        assert "ir-embed" in svg_text and "entity-stage_collect" in svg_text
        assert "layer-entities" in svg_text and "layer-relations" in svg_text

        # 3b. chart rendering (bar) and source-preserving edit
        chart_ir = ROOT / "examples/synthetic-chart/diagram-ir.json"
        h.run("plan_chart", [SCRIPTS / "plan_diagram.py", chart_ir, "--out", work / "chart-layout.json"])
        chart_out = work / "rendered-chart"
        h.run("render_chart", [SCRIPTS / "render_diagram.py", chart_ir,
                               work / "chart-layout.json", "--outdir", chart_out,
                               "--prefix", "figure04", "--dpi", "150", "--pptx"])
        h.run("verify_chart", [SCRIPTS / "verify_diagram.py", chart_ir,
                               "--svg", chart_out / "figure04.svg",
                               "--png", chart_out / "figure04.png",
                               "--pdf", chart_out / "figure04.pdf",
                               "--layout", work / "chart-layout.json", "--dpi", "150",
                               "--out", chart_out / "verify.json"])
        chart_svg = (chart_out / "figure04.svg").read_text(encoding="utf-8")
        assert "layer-chart" in chart_svg and "chart-series-0" in chart_svg

        # 3c. numeric parameter drawn on an apparatus part (the data-encoding element)
        param_ir = copy.deepcopy(load_ir(EXAMPLE))
        first = param_ir["entities"][0]
        pev = {"quote": "the fixture states the feed rate is 2.5 mL/min",
               "locator": "S2", "source": "source.md"}
        param_ir["parameters"] = [{"id": "feed-rate", "label": "feed rate", "value": 2.5,
                                   "unit": "mL/min", "attach_to": first["id"], "evidence": pev}]
        param_path = work / "param-ir.json"; write(param_path, param_ir)
        h.run("plan_parameter", [SCRIPTS / "plan_diagram.py", param_path, "--out", work / "param-layout.json"])
        param_out = work / "rendered-param"
        h.run("render_parameter", [SCRIPTS / "render_diagram.py", param_path,
                                   work / "param-layout.json", "--outdir", param_out,
                                   "--prefix", "figure05", "--dpi", "150"])
        h.run("verify_parameter", [SCRIPTS / "verify_diagram.py", param_path,
                                   "--svg", param_out / "figure05.svg",
                                   "--png", param_out / "figure05.png",
                                   "--pdf", param_out / "figure05.pdf",
                                   "--layout", work / "param-layout.json", "--dpi", "150",
                                   "--out", param_out / "verify.json"])
        param_svg = (param_out / "figure05.svg").read_text(encoding="utf-8")
        assert "annotation-feed-rate" in param_svg and "layer-annotations" in param_svg
        bad_param = copy.deepcopy(param_ir)
        bad_param["parameters"][0]["value"] = 3.1
        bad_param_path = work / "param-bad.json"; write(bad_param_path, bad_param)
        h.run("parameter_value_absent_from_quote_rejected",
              [SCRIPTS / "plan_diagram.py", bad_param_path, "--out", work / "param-bad-layout.json"], 2)

        edits = {"source": str(chart_out / "figure04.svg"),
                 "ops": [{"op": "relabel", "selector": {"text": "Coating A"}, "value": "Coating A (revised)",
                          "reason": "renumber label", "basis": "source.md"}]}
        edits_path = work / "edits.json"; write(edits_path, edits)
        edit_out = work / "edited"
        h.run("edit_source", [SCRIPTS / "edit_source.py", edits_path, "--outdir", edit_out,
                              "--dpi", "150", "--report", edit_out / "edit-report.json"])
        edit_rep = json.loads((edit_out / "edit-report.json").read_text(encoding="utf-8"))
        assert edit_rep["status"] == "ok" and edit_rep["ops"][0]["status"] == "ok"
        edited_svg = (edit_out / "figure04.svg").read_text(encoding="utf-8")
        assert "Coating A (revised)" in edited_svg

        # 4. negative probes
        bad = copy.deepcopy(ir)
        bad["relations"][0]["to"] = "missing_stage"  # dangling endpoint
        bad_path = work / "bad-dangling.json"; write(bad_path, bad)
        p = subprocess.run([sys.executable, str(SCRIPTS / "plan_diagram.py"), str(bad_path), "--out", str(work / "bad-layout.json")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        h.steps["dangling_relation_rejected"] = {"actual_returncode": p.returncode, "expected_returncode": 2}
        assert p.returncode == 2

        bad2 = copy.deepcopy(ir)
        bad2["steps"][2]["number"] = 9  # broken 1..N sequence
        bad2_path = work / "bad-sequence.json"; write(bad2_path, bad2)
        p = subprocess.run([sys.executable, str(SCRIPTS / "plan_diagram.py"), str(bad2_path), "--out", str(work / "bad2-layout.json")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        h.steps["broken_step_sequence_rejected"] = {"actual_returncode": p.returncode, "expected_returncode": 2}
        assert p.returncode == 2

        bad3 = copy.deepcopy(ir)
        del bad3["entities"][0]["evidence"]  # missing traceability
        bad3_path = work / "bad-evidence.json"; write(bad3_path, bad3)
        p = subprocess.run([sys.executable, str(SCRIPTS / "plan_diagram.py"), str(bad3_path), "--out", str(work / "bad3-layout.json")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        h.steps["missing_evidence_rejected"] = {"actual_returncode": p.returncode, "expected_returncode": 2}
        assert p.returncode == 2

        result = {"status": "diagram_checks_pass", "steps": h.steps, "checks": len(v["checks"]),
                  "local_boundary": "synthetic fixture only; not a platform case, benchmark result or cross-agent comparison"}
        save_ir(work / "smoke-summary.json", result)
        print(json.dumps({"status": result["status"], "steps": len(h.steps), "verify_checks": len(v["checks"])}, ensure_ascii=False))
        return 0
    except Exception as exc:
        save_ir(work / "smoke-summary.json", {"status": "fail", "error": str(exc), "steps": h.steps})
        print(type(exc).__name__ + ": " + str(exc)); return 1


if __name__ == "__main__":
    raise SystemExit(main())
