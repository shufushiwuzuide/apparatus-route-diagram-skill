"""verify_diagram.py — independent read-back of the rendered diagram.

Re-opens the editable SVG as XML and confirms every entity/relation/step/legend
gid is present, the element->source metadata block exists, and text stays
editable; then checks the PNG raster size against the canvas and the PDF header.
Technical checks only — they do not certify scientific correctness (LLM Judge).
"""
from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from diagram_ir import load_ir


def _svg_ids(svg_path):
    try:
        root = ET.parse(svg_path).getroot()
    except ET.ParseError as exc:
        return None, [], str(exc)
    ids = set()
    for el in root.iter():
        gid = el.get("id")
        if gid:
            ids.add(gid)
    text_count = sum(1 for el in root.iter() if el.tag.endswith("text"))
    layers = sorted(gid for gid in ids if gid.startswith("layer-"))
    meta_ir = any(el.get("id") == "ir-embed" for el in root.iter() if el.tag.endswith("metadata"))
    return root, ids, {"text_count": text_count, "has_metadata": meta_ir, "layers": layers}


def _text_width_pt(text, fontsize):
    """Rough rendered width: CJK ~1.0em, latin ~0.55em."""
    units = 0.0
    for ch in str(text):
        units += 1.0 if ord(ch) > 0x2E80 else 0.55
    return units * fontsize


def _layout_checks(layout, checks, warnings):
    """Box overlap and label-fit sanity so unreadable layouts surface early."""
    ents = [e for e in layout.get("entities", []) if all(k in e for k in ("x", "y", "w", "h"))]
    overlaps = []
    for i in range(len(ents)):
        for j in range(i + 1, len(ents)):
            a, b = ents[i], ents[j]
            ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            if ox > 0.02 and oy > 0.02:
                overlaps.append(f"{a['id']}~{b['id']}")
    checks.append({"id": "boxes_do_not_overlap", "pass": not overlaps,
                   "detail": ", ".join(overlaps[:6]) or "no overlapping entity boxes"})
    if overlaps:
        warnings.append({"code": "boxes_overlap",
                         "message": "overlapping entity boxes: " + ", ".join(overlaps[:6])})

    tight = []
    for e in ents:
        usable = e["w"] * 72.0 - 10.0          # points available inside the box
        need = _text_width_pt(e.get("label", ""), 10)
        if need > usable:
            tight.append(e["id"])
    checks.append({"id": "labels_fit", "pass": not tight,
                   "detail": ", ".join(tight[:6]) or "labels fit their boxes"})
    if tight:
        warnings.append({"code": "label_may_overflow",
                         "message": "long label may overflow (wraps or clips): " + ", ".join(tight[:6])})


def verify(ir, svg, png, pdf, dpi, canvas, layout=None):
    checks, errors, warnings = [], [], []
    svg, png, pdf = Path(svg), Path(png), Path(pdf)
    is_chart = ir.get("figure_kind") == "chart"

    if not svg.is_file():
        return {"status": "fail", "errors": [{"code": "svg_missing", "message": str(svg)}], "checks": [], "warnings": []}

    root, ids, extra = _svg_ids(svg)
    if root is None:
        errors.append({"code": "svg_invalid_xml", "message": extra})
        checks.append({"id": "svg_parses", "pass": False})
    else:
        checks.append({"id": "svg_parses", "pass": True, "detail": f"{extra['text_count']} text elements"})
        if extra["text_count"] < 1:
            errors.append({"code": "svg_not_editable", "message": "no <text> elements; text is not editable"})
        if not extra["has_metadata"]:
            warnings.append({"code": "ir_metadata_missing", "message": "no <metadata id=ir-embed> with the full IR"})
        layers = extra["layers"]
        required_layers = ["layer-chart"] if is_chart else ["layer-entities", "layer-relations"]
        for want in required_layers:
            if want not in layers:
                warnings.append({"code": "layer_missing", "message": f"expected named layer {want}"})
        checks.append({"id": "svg_layers", "pass": bool(layers), "detail": ", ".join(layers) or "no named layers"})

    # entity/relation/step/legend ids (entity boxes only for non-chart figures;
    # charts render series/points from data_encoding instead of entity boxes)
    expected = set()
    if not is_chart:
        for e in ir.get("entities", []):
            expected.add("entity-" + e["id"])
            expected.add("label-" + e["id"])
        for prm in ir.get("parameters") or []:
            expected.add("annotation-" + prm["id"])
        for r in ir.get("relations", []):
            expected.add("relation-" + r["id"])
        for s in ir.get("steps", []):
            expected.add("step-" + str(s.get("id", s.get("number"))))
        expected.add("title")
    if is_chart:
        for si in range(len(ir.get("data_encoding", []))):
            expected.add("chart-series-" + str(si))
        expected.add("title")

    if ids:
        missing = sorted(x for x in expected if x not in ids)
        checks.append({"id": "elements_present", "pass": not missing, "detail": f"{len(expected) - len(missing)}/{len(expected)} gids found"})
        if missing:
            errors.append({"code": "elements_missing_in_svg", "message": "missing: " + ", ".join(missing[:12])})

    # PNG dimensions vs canvas
    if png.is_file() and png.stat().st_size > 200:
        try:
            from PIL import Image
            with Image.open(png) as im:
                w, h = im.size
            exp_w = int(round(canvas["width_in"] * dpi))
            exp_h = int(round(canvas["height_in"] * dpi))
            ok = abs(w - exp_w) <= 6 and abs(h - exp_h) <= 6
            checks.append({"id": "png_resolution", "pass": ok,
                           "detail": f"{w}x{h} vs expected ~{exp_w}x{exp_h}"})
            if not ok:
                warnings.append({"code": "png_size_mismatch", "message": f"{w}x{h} vs {exp_w}x{exp_h}"})
        except Exception as exc:
            warnings.append({"code": "png_unreadable", "message": str(exc)})
    else:
        errors.append({"code": "png_missing", "message": "no rendered PNG"})

    if pdf.is_file() and pdf.stat().st_size > 200:
        head = pdf.read_bytes()[:8]
        checks.append({"id": "pdf_valid", "pass": head.startswith(b"%PDF"), "detail": f"{pdf.stat().st_size} bytes"})
        if not head.startswith(b"%PDF"):
            errors.append({"code": "pdf_invalid", "message": "missing %PDF header"})
    else:
        errors.append({"code": "pdf_missing", "message": "no rendered PDF"})

    status = "fail" if errors else "pass"
    if layout:
        _layout_checks(layout, checks, warnings)
    return {"status": status, "svg": str(svg), "checks": checks, "errors": errors, "warnings": warnings,
            "note": "technical render/export checks only; scientific correctness is judged separately"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ir")
    ap.add_argument("--svg", required=True)
    ap.add_argument("--png", required=True)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--layout", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    ir = load_ir(args.ir)
    layout = load_ir(args.layout)
    result = verify(ir, args.svg, args.png, args.pdf, args.dpi, layout["canvas"], layout)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": result["status"], "checks": len(result["checks"]),
                      "errors": len(result["errors"]), "warnings": len(result["warnings"])}, ensure_ascii=False))
    return 1 if result["status"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
