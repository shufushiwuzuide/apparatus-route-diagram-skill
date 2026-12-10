"""diagram_ir.py — source-bound intermediate representation for apparatus/route figures.

The core intellectual step this Skill adds is a structured
"entities — relations — steps — flows" representation parsed from the source
material, validated BEFORE any drawing. Every element carries an evidence
{quote, locator, source}; layout happens only after the IR is grounded.

Schema: apparatus-route-diagram/1.0
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

SCHEMA = "apparatus-route-diagram/1.0"
FIGURE_KINDS = ("apparatus", "flowchart", "technical_route", "chart", "mechanism")
ENTITY_ROLES = ("part", "container", "source", "sink", "waste", "instrument",
                "sample", "reagent", "stage", "milestone", "input", "output",
                "branch", "terminus", "other")
RELATION_KINDS = ("material", "energy", "information", "mechanical", "control", "data")
FLOW_DIRECTIONS = ("forward", "reverse", "bidirectional")
CHART_TYPES = ("bar", "line", "scatter")
VALID_IDS = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


def _diagnostic(code, path, message):
    return {"code": code, "path": path, "message": message}


def _evidence_ok(ev):
    if not isinstance(ev, dict):
        return _diagnostic("evidence_missing", "$", "use {quote, locator, source}")
    for key in ("quote", "locator", "source"):
        if not isinstance(ev.get(key), str) or not ev[key].strip():
            return _diagnostic("evidence_" + key + "_missing", "." + key,
                               "every element must be traceable to a source excerpt")
    return None


def validate(ir):
    """Return (errors, warnings). errors must be empty before rendering."""
    errors, warnings = [], []
    if not isinstance(ir, dict):
        return [_diagnostic("ir_not_object", "$", "IR must be a JSON object")], warnings
    if ir.get("schema") != SCHEMA:
        errors.append(_diagnostic("schema_mismatch", "$.schema", "expected " + SCHEMA))
    for field in ("figure_id", "title", "figure_kind"):
        if not isinstance(ir.get(field), str) or not ir[field].strip():
            errors.append(_diagnostic(field + "_missing", "$." + field, "required"))
    if ir.get("figure_kind") not in FIGURE_KINDS:
        errors.append(_diagnostic("figure_kind_invalid", "$.figure_kind",
                                  "one of " + ", ".join(FIGURE_KINDS)))
    title_ev = _evidence_ok(ir.get("title_evidence"))
    if title_ev:
        errors.append(title_ev)

    # --- entities ---
    entities = ir.get("entities")
    if not isinstance(entities, list) or not entities:
        errors.append(_diagnostic("entities_missing", "$.entities", "at least one grounded entity"))
        entities = []
    seen_ids, seen_labels = {}, {}
    for i, e in enumerate(entities):
        p = f"$.entities[{i}]"
        if not isinstance(e, dict):
            errors.append(_diagnostic("entity_not_object", p, "object required")); continue
        eid = e.get("id")
        if not isinstance(eid, str) or not VALID_IDS.match(eid):
            errors.append(_diagnostic("entity_id_invalid", p + ".id", "stable slug id"))
        elif eid in seen_ids:
            errors.append(_diagnostic("duplicate_entity_id", p + ".id", eid))
        else:
            seen_ids[eid] = True
        label = e.get("label")
        if not isinstance(label, str) or not label.strip():
            errors.append(_diagnostic("entity_label_missing", p + ".label", "label must be the source name"))
        else:
            if label in seen_labels:
                warnings.append(_diagnostic("entity_label_duplicated", p + ".label",
                                            f"label '{label}' reused; disambiguate with distinct ids"))
            seen_labels[label] = True
        if e.get("role") not in ENTITY_ROLES:
            errors.append(_diagnostic("entity_role_invalid", p + ".role",
                                      "one of " + ", ".join(ENTITY_ROLES)))
        ev = _evidence_ok(e.get("evidence"))
        if ev:
            errors.append(ev)

    # --- parameters (numeric data encoded on the figure) ---
    parameters = ir.get("parameters", [])
    if parameters is not None and not isinstance(parameters, list):
        errors.append(_diagnostic("parameters_not_list", "$.parameters", "list required")); parameters = []
    seen_param_ids = set()
    for i, prm in enumerate(parameters or []):
        p = f"$.parameters[{i}]"
        if not isinstance(prm, dict):
            errors.append(_diagnostic("parameter_not_object", p, "object required")); continue
        pid = prm.get("id")
        if not isinstance(pid, str) or not VALID_IDS.match(pid):
            errors.append(_diagnostic("parameter_id_invalid", p + ".id", "stable slug id"))
        elif pid in seen_param_ids:
            errors.append(_diagnostic("duplicate_parameter_id", p + ".id", pid))
        else:
            seen_param_ids.add(pid)
        if not isinstance(prm.get("label"), str) or not prm["label"].strip():
            errors.append(_diagnostic("parameter_label_missing", p + ".label", "name the quantity (flow rate, temperature, volume)"))
        value = prm.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            errors.append(_diagnostic("parameter_value_invalid", p + ".value", "a real measured/declared number, not null or text"))
        if not isinstance(prm.get("unit"), str):
            errors.append(_diagnostic("parameter_unit_missing", p + ".unit", "explicit unit; use '' only when dimensionless"))
        target = prm.get("attach_to")
        if not isinstance(target, str) or target not in seen_ids:
            errors.append(_diagnostic("parameter_attach_invalid", p + ".attach_to",
                                      "must be an existing entity id so the number sits on the right part"))
        ev = _evidence_ok(prm.get("evidence"))
        if ev:
            errors.append(ev)
        else:
            quote = str(prm["evidence"].get("quote", ""))
            digits = str(value) if not isinstance(value, float) else ("%g" % value)
            if digits not in quote:
                errors.append(_diagnostic("parameter_value_not_verbatim", p + ".evidence.quote",
                                          f"quote must contain '{digits}' so the number is not a paraphrase"))
            unit = (prm.get("unit") or "").strip()
            if unit and unit not in quote:
                errors.append(_diagnostic("parameter_unit_not_verbatim", p + ".evidence.quote",
                                          f"quote must contain the unit '{unit}' that is drawn on the figure"))

    # --- relations ---
    relations = ir.get("relations", [])
    if not isinstance(relations, list):
        errors.append(_diagnostic("relations_not_list", "$.relations", "list required")); relations = []
    used_kinds = set()
    for i, r in enumerate(relations):
        p = f"$.relations[{i}]"
        if not isinstance(r, dict):
            errors.append(_diagnostic("relation_not_object", p, "object required")); continue
        rid = r.get("id")
        if not isinstance(rid, str) or not VALID_IDS.match(rid):
            errors.append(_diagnostic("relation_id_invalid", p + ".id", "stable slug id"))
        for end in ("from", "to"):
            if r.get(end) not in seen_ids:
                errors.append(_diagnostic("relation_endpoint_missing", p + "." + end,
                                          f"'{r.get(end)}' must reference an existing entity id"))
        if r.get("kind") not in RELATION_KINDS:
            errors.append(_diagnostic("relation_kind_invalid", p + ".kind",
                                      "one of " + ", ".join(RELATION_KINDS)))
        else:
            used_kinds.add(r["kind"])
        if r.get("direction") not in FLOW_DIRECTIONS:
            errors.append(_diagnostic("relation_direction_invalid", p + ".direction",
                                      "one of " + ", ".join(FLOW_DIRECTIONS)))
        ev = _evidence_ok(r.get("evidence"))
        if ev:
            errors.append(ev)
        if r.get("from") == r.get("to") and r.get("kind") != "control":
            warnings.append(_diagnostic("relation_self_loop", p, "self-loop must be justified (e.g. recycle)"))

    # --- steps (flowcharts / routes) ---
    steps = ir.get("steps", [])
    if ir.get("figure_kind") in ("flowchart", "technical_route") and not steps:
        errors.append(_diagnostic("steps_missing", "$.steps", "flow/route figures need ordered steps"))
    if not isinstance(steps, list):
        errors.append(_diagnostic("steps_not_list", "$.steps", "list required")); steps = []
    numbers = []
    for i, s in enumerate(steps):
        p = f"$.steps[{i}]"
        if not isinstance(s, dict):
            errors.append(_diagnostic("step_not_object", p, "object required")); continue
        n = s.get("number")
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            errors.append(_diagnostic("step_number_invalid", p + ".number", "positive integer"))
        else:
            numbers.append(n)
        if not isinstance(s.get("text"), str) or not s["text"].strip():
            errors.append(_diagnostic("step_text_missing", p + ".text", "step must name the action"))
        ev = _evidence_ok(s.get("evidence"))
        if ev:
            errors.append(ev)
    if numbers:
        expected = list(range(1, len(numbers) + 1))
        if sorted(numbers) != expected:
            errors.append(_diagnostic("step_sequence_broken", "$.steps",
                                      "step numbers must be a contiguous 1..N sequence matching the source order"))

    # --- legend ---
    legend = ir.get("legend", [])
    if not isinstance(legend, list) or not legend:
        warnings.append(_diagnostic("legend_missing", "$.legend", "no legend; add key/label entries"))
        legend = []
    legend_keys = set()
    for i, l in enumerate(legend):
        p = f"$.legend[{i}]"
        if not isinstance(l, dict):
            errors.append(_diagnostic("legend_not_object", p, "object required")); continue
        if not isinstance(l.get("key"), str) or not l["key"].strip():
            errors.append(_diagnostic("legend_key_missing", p + ".key", "stable key"))
        else:
            legend_keys.add(l["key"])
        if not isinstance(l.get("label"), str) or not l["label"].strip():
            errors.append(_diagnostic("legend_label_missing", p + ".label", "human-readable meaning"))
        ev = _evidence_ok(l.get("evidence"))
        if ev:
            errors.append(ev)
    # every used kind/direction should have a legend entry
    for k in used_kinds:
        if k not in legend_keys:
            warnings.append(_diagnostic("legend_key_unused", "$.legend",
                                        f"relation kind '{k}' has no legend entry"))

    # --- data encoding (charts) ---
    data = ir.get("data_encoding", [])
    if ir.get("figure_kind") == "chart" and not data:
        errors.append(_diagnostic("data_missing", "$.data_encoding", "charts need actual source data"))
    if not isinstance(data, list):
        errors.append(_diagnostic("data_not_list", "$.data_encoding", "list required")); data = []
    chart_type = ir.get("chart_type")
    if ir.get("figure_kind") == "chart" and chart_type not in CHART_TYPES:
        errors.append(_diagnostic("chart_type_invalid", "$.chart_type",
                                  "one of " + ", ".join(CHART_TYPES)))
    for i, d in enumerate(data):
        p = f"$.data_encoding[{i}]"
        if not isinstance(d, dict):
            errors.append(_diagnostic("data_not_object", p, "object required")); continue
        if not isinstance(d.get("series"), str) or not d["series"].strip():
            errors.append(_diagnostic("data_series_missing", p + ".series", "series name required"))
        points = d.get("points", [])
        if not isinstance(points, list) or not points:
            errors.append(_diagnostic("data_points_missing", p + ".points", "numeric points required"))
        ev = _evidence_ok(d.get("evidence"))
        if ev:
            errors.append(ev)
        x_labels = d.get("x_labels")
        if x_labels is not None and (not isinstance(x_labels, list) or len(x_labels) != len(points)):
            errors.append(_diagnostic("data_x_labels_invalid", p + ".x_labels",
                                      "x_labels must align 1:1 with points when present"))
        for j, pt in enumerate(points):
            if not isinstance(pt, (int, float)) or isinstance(pt, bool):
                errors.append(_diagnostic("data_point_invalid", f"{p}.points[{j}]", "numeric value"))
            elif isinstance(pt, float) and not str(pt) in str(d.get("evidence", {}).get("quote", "")):
                warnings.append(_diagnostic("data_point_not_in_quote", f"{p}.points[{j}]",
                                            "numeric value not found verbatim in source quote; keep exact precision"))

    return errors, warnings


def load_ir(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_ir(path, ir):
    Path(path).write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")


def report(ir, path):
    errors, warnings = validate(ir)
    return {"status": "fail" if errors else "pass", "path": path,
            "errors": errors, "warnings": warnings}
