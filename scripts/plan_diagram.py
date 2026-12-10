"""plan_diagram.py — validate the IR and compute a deterministic, explainable layout.

The layout is a function of the IR only, so the same input reproduces the same
figure (reproducibility). Geometry hints in the IR are honored; otherwise a
role-aware default is used: a left-to-right/top-to-bottom flow for sequences,
a grid for apparatus, and category positions for charts.
"""
from __future__ import annotations

import argparse
import json
import math as _math
from pathlib import Path

from diagram_ir import load_ir, save_ir, report, SCHEMA, FIGURE_KINDS

BOX_W, BOX_H = 1.9, 0.95
GAP_X, GAP_Y = 0.55, 0.75
MARGIN = 0.6


def _num(v, default):
    try:
        f = float(v)
        return f if f == f and abs(f) < 1e6 else default
    except (TypeError, ValueError):
        return default


def _grid_layout(entities, ncols=3):
    ncols = max(1, min(ncols, max(1, len(entities))))
    positions = {}
    for i, e in enumerate(entities):
        hint = e.get("geometry_hint") or {}
        if all(k in hint for k in ("x", "y", "w", "h")):
            positions[e["id"]] = (_num(hint["x"], 0), _num(hint["y"], 0),
                                  _num(hint["w"], BOX_W), _num(hint["h"], BOX_H))
            continue
        col, row = i % ncols, i // ncols
        x = MARGIN + col * (BOX_W + GAP_X)
        nrows = (len(entities) + ncols - 1) // ncols
        y = (nrows - 1 - row) * (BOX_H + GAP_Y)  # index 0 at top
        positions[e["id"]] = (x, y, BOX_W, BOX_H)
    return positions


def _flow_layout(entities, steps):
    """Vertical single-column flow in step order; entities without steps appended."""
    positions = {}
    order = []
    seen = set()
    for s in sorted(steps, key=lambda s: s.get("number", 0)):
        for key in ("entity_id", "id"):
            if s.get(key):
                eid = s[key]
                if eid in {e["id"] for e in entities} and eid not in seen:
                    order.append(eid); seen.add(eid)
                break
    for e in entities:
        if e["id"] not in seen:
            order.append(e["id"]); seen.add(e["id"])
    w = 3.0
    for i, eid in enumerate(order):
        hint = next((e.get("geometry_hint") or {}) for e in entities if e["id"] == eid)
        if all(k in hint for k in ("x", "y", "w", "h")):
            positions[eid] = (_num(hint["x"], 0), _num(hint["y"], 0),
                              _num(hint["w"], w), _num(hint["h"], BOX_H))
        else:
            positions[eid] = (MARGIN, (len(order) - 1 - i) * (BOX_H + GAP_Y), w, BOX_H)
    return positions


def _anchor(src, dst):
    x1, y1, w1, h1 = src
    x2, y2, w2, h2 = dst
    c1 = (x1 + w1 / 2, y1 + h1 / 2)
    c2 = (x2 + w2 / 2, y2 + h2 / 2)
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    if abs(dx) >= abs(dy):
        if dx >= 0:
            return (x1 + w1, c1[1], x2, c2[1], "right", "left")
        return (x1, c1[1], x2 + w2, c2[1], "left", "right")
    if dy >= 0:
        return (c1[0], y1 + h1, c2[0], y2, "bottom", "top")
    return (c1[0], y1, c2[0], y2 + h2, "top", "bottom")


def layout(ir):
    kind = ir.get("figure_kind", "apparatus")
    entities = ir.get("entities", [])
    steps = ir.get("steps", [])
    by_id = {e["id"]: e for e in entities}

    if kind == "chart":
        # charts use data_encoding (not entity boxes); canvas from constraints
        cons = ir.get("constraints") or {}
        width = _num(cons.get("canvas_width_in"), 6.5)
        height = _num(cons.get("canvas_height_in"), 4.5)
        return {
            "schema": SCHEMA, "figure_id": ir.get("figure_id"), "figure_kind": kind,
            "canvas": {"width_in": round(width, 2), "height_in": round(height, 2)},
            "entities": [], "relations": [], "steps": [],
            "legend": {"x": round(width / 2.0, 2), "y": 0.15, "entries": ir.get("legend", [])},
            "title": {"x": round(width / 2.0, 2), "y": round(height - 0.5, 2), "text": ir.get("title", "")},
            "ncols": 1,
        }

    if kind in ("flowchart", "technical_route"):
        positions = _flow_layout(entities, steps)
        ncols = 1
    elif kind == "chart":
        positions = _grid_layout(entities, ncols=max(1, len(entities)))
        ncols = max(1, len(entities))
    else:
        # One row while the units fit in the four-column band; this is the layout the
        # higher-scoring runs used, so the grid stays as-is rather than being tuned
        # without a measurement.
        ncols = min(4, max(1, len(entities))) if entities else 1
        positions = _grid_layout(entities, ncols=ncols)

    # reserve bottom space for the legend (matplotlib y=0 is the bottom edge)
    legend_space = 0.7
    min_y = min([p[1] for p in positions.values()], default=0.0)
    if min_y < legend_space:
        shift = legend_space - min_y
        positions = {pid: (x, y + shift, w, h) for pid, (x, y, w, h) in positions.items()}

    # horizontal centering: canvas fits the real content width, then the content is
    # centered inside it (a fixed-width canvas used to leave the right side empty).
    min_x = min([p[0] for p in positions.values()], default=MARGIN)
    max_x = max([p[0] + p[2] for p in positions.values()], default=4.0)
    content_w = max_x - min_x
    width = max(6.0, content_w + 2 * MARGIN)
    shift_x = (width - content_w) / 2.0 - min_x
    if abs(shift_x) > 1e-9:
        positions = {pid: (x + shift_x, y, w, h) for pid, (x, y, w, h) in positions.items()}

    # relations: anchor points (using final positions), with optional perpendicular
    # offset (route_offset / from_frac+to_frac) and explicit waypoints routing.
    rel_layout = []
    pair_counts = {}
    for r in ir.get("relations", []):
        a, b = positions.get(r.get("from")), positions.get(r.get("to"))
        if a is None or b is None:
            continue
        x1, y1, x2, y2, an1, an2 = _anchor(a, b)
        # perpendicular offset to separate parallel edges sharing an endpoint pair
        key = (r.get("from"), r.get("to"))
        pair_counts[key] = pair_counts.get(key, 0) + 1
        route_offset = r.get("route_offset")
        if route_offset is None and (r.get("from_frac") is not None or r.get("to_frac") is not None):
            route_offset = float(r.get("from_frac", 0.5)) - float(r.get("to_frac", 0.5))
        if route_offset is None and pair_counts[key] > 1:
            n = pair_counts[key]
            route_offset = (n - 1) / 2 * 0.3 if n % 2 else -n / 2 * 0.3
        if route_offset:
            dx, dy = x2 - x1, y2 - y1
            length = (dx * dx + dy * dy) ** 0.5 or 1.0
            px, py = -dy / length, dx / length  # unit perpendicular
            x1 += px * route_offset; y1 += py * route_offset
            x2 += px * route_offset; y2 += py * route_offset
        waypoints = r.get("waypoints")
        if isinstance(waypoints, list) and len(waypoints) >= 2:
            x1, y1 = waypoints[0][0], waypoints[0][1]
            x2, y2 = waypoints[-1][0], waypoints[-1][1]
        rel_layout.append({"id": r.get("id"), "from": r.get("from"), "to": r.get("to"),
                           "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                           "anchor_from": an1, "anchor_to": an2,
                           "kind": r.get("kind"), "direction": r.get("direction"),
                           "label": r.get("label", ""),
                           "waypoints": waypoints if isinstance(waypoints, list) else None})

    # steps are rendered inside their entity box when step.entity_id maps to an entity;
    # otherwise they are their own boxes.
    step_layout = []
    for i, s in enumerate(sorted(steps, key=lambda s: s.get("number", 0))):
        eid = s.get("entity_id") or s.get("id")
        if eid in positions:
            x, y, w, h = positions[eid]
            step_layout.append({"id": s.get("id", f"S{s.get('number', i+1)}"),
                                "number": s.get("number", i + 1), "entity_id": eid,
                                "x": x, "y": y, "w": w, "h": h})
        else:
            step_layout.append({"id": s.get("id", f"S{s.get('number', i+1)}"),
                                "number": s.get("number", i + 1), "entity_id": None,
                                "x": MARGIN, "y": MARGIN + i * (BOX_H + GAP_Y), "w": 3.0, "h": BOX_H})

    # canvas size (title above the top entity, legend centered at the bottom)
    max_y_top = max([p[1] + p[3] for p in positions.values()], default=3.0)
    height = max(4.0, max_y_top + 1.15)
    legend_entries = ir.get("legend", [])
    legend_y = 0.2 if legend_entries else height - 0.3

    return {
        "schema": SCHEMA,
        "figure_id": ir.get("figure_id"),
        "figure_kind": kind,
        "canvas": {"width_in": round(width, 2), "height_in": round(height, 2)},
        "entities": [{"id": e["id"], "label": e["label"], "role": e.get("role"),
                      "x": positions[e["id"]][0], "y": positions[e["id"]][1],
                      "w": positions[e["id"]][2], "h": positions[e["id"]][3]} for e in entities],
        "relations": rel_layout,
        "steps": step_layout,
        "legend": {"x": round(width / 2.0, 2), "y": round(legend_y, 2), "entries": legend_entries},
        "title": {"x": round(width / 2.0, 2), "y": round(max_y_top + 0.6, 2), "text": ir.get("title", "")},
        "ncols": ncols,
        # Numeric parameters ride along so the renderer can draw them onto the right part.
        "parameters": [{"id": p["id"], "label": p["label"], "value": p["value"],
                        "unit": p.get("unit", ""), "attach_to": p["attach_to"]}
                       for p in (ir.get("parameters") or [])],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ir")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    try:
        ir = load_ir(args.ir)
        rep = report(ir, args.ir)
        if rep["status"] == "fail":
            save_ir(args.out + ".check.json", rep)
            for e in rep["errors"]:
                print(e["code"], e["path"], e["message"])
            print("status invalid_ir errors", len(rep["errors"]))
            return 2
        lay = layout(ir)
        save_ir(args.out, lay)
        print(json.dumps({"status": "ok", "canvas": lay["canvas"],
                          "entities": len(lay["entities"]), "relations": len(lay["relations"]),
                          "out": args.out}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(type(exc).__name__ + ": " + str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
