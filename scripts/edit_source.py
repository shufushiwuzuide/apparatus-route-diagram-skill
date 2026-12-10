"""edit_source.py — source-preserving edits to an existing editable SVG figure.

Apply a minimal, explicit op list to an input SVG while preserving every
untouched element; each op records before/after/reason/basis (edit_log), the
original is never overwritten (a backup copy is kept), and PNG/PDF previews are
re-exported from the edited SVG via the same conversion chain as render_diagram.
Supported ops: relabel, set_text, recolor, remove, add_text_annotation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _tag(el):
    return el.tag.rsplit("}", 1)[-1]


def _text_content(el):
    return "".join(el.itertext()).strip()


def _iter_elements(root):
    yield root
    for el in root.iter():
        yield el


def _find_by_id(root, eid):
    for el in _iter_elements(root):
        if el.get("id") == eid:
            return el
    return None


def _find_text_el(root, needle):
    for el in _iter_elements(root):
        if _tag(el) in ("text", "tspan") and needle in _text_content(el):
            return el
    return None


def _apply_op(root, op):
    """Return (status, detail). Mutates root in place."""
    opname = op.get("op")
    sel = op.get("selector") or {}
    if opname == "relabel" or opname == "set_text":
        el = _find_by_id(root, sel.get("id")) if sel.get("id") else None
        if el is None and sel.get("text"):
            el = _find_text_el(root, sel["text"])
        if el is None:
            return "fail", "no element matched selector " + json.dumps(sel)
        before = _text_content(el)
        value = op["value"]
        for t in el.iter():
            if _tag(t) == "text" or _tag(t) == "tspan":
                if len(list(t)) == 0:
                    t.text = value
        # also clear any nested tspans that would duplicate the label
        for t in el.iter():
            if _tag(t) == "tspan" and t is not el:
                t.text = ""
        return "ok", {"before": before, "after": value}

    if opname == "recolor":
        el = _find_by_id(root, sel.get("id")) if sel.get("id") else None
        if el is None:
            return "fail", "no element with id " + str(sel.get("id"))
        before = {"fill": el.get("fill"), "stroke": el.get("stroke")}
        if "fill" in op:
            el.set("fill", op["fill"])
        if "stroke" in op:
            el.set("stroke", op["stroke"])
        if "color" in op and "fill" not in op:
            el.set("fill", op["color"])
            el.set("stroke", op["color"])
        return "ok", {"before": before, "after": {"fill": el.get("fill"), "stroke": el.get("stroke")}}

    if opname == "remove":
        el = _find_by_id(root, sel.get("id")) if sel.get("id") else None
        if el is None and sel.get("text"):
            el = _find_text_el(root, sel["text"])
        if el is None:
            return "fail", "no element matched selector " + json.dumps(sel)
        parent = None
        for p in _iter_elements(root):
            if el in list(p):
                parent = p
                break
        if parent is None:
            parent = root
        parent.remove(el)
        return "ok", {"before": _text_content(el) or el.get("id"), "after": None}

    if opname == "add_text_annotation":
        x, y = float(op.get("x", 0)), float(op.get("y", 0))
        text = op.get("value", "")
        gid = op.get("id", "annotation-" + str(abs(hash(text)) % 100000))
        g = ET.SubElement(root, f"{{{SVG_NS}}}g")
        g.set("id", gid)
        t = ET.SubElement(g, f"{{{SVG_NS}}}text")
        t.set("x", str(x)); t.set("y", str(y))
        t.set("font-size", op.get("font_size", "10"))
        t.set("fill", op.get("fill", "#b03a2e"))
        t.text = text
        return "ok", {"before": None, "after": text, "id": gid}

    return "fail", "unknown op " + str(opname)


def _convert(svg_path, outdir, dpi):
    result = {"png": None, "pdf": None}
    rsvg = shutil.which("rsvg-convert")
    png = outdir / (svg_path.stem + ".png")
    pdf = outdir / (svg_path.stem + ".pdf")
    if rsvg:
        try:
            p = subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-f", "png",
                                str(svg_path), "-o", str(png)], capture_output=True, timeout=120)
            if p.returncode == 0 and png.stat().st_size > 200:
                result["png"] = str(png)
            p = subprocess.run([rsvg, "-f", "pdf", str(svg_path), "-o", str(pdf)],
                               capture_output=True, timeout=120)
            if p.returncode == 0 and pdf.stat().st_size > 200:
                result["pdf"] = str(pdf)
        except (OSError, subprocess.TimeoutExpired):
            pass
    if not result["png"] or not result["pdf"]:
        try:
            import cairosvg
            if not result["png"]:
                cairosvg.svg2png(url=str(svg_path), write_to=str(png), dpi=dpi)
                result["png"] = str(png)
            if not result["pdf"]:
                cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf))
                result["pdf"] = str(pdf)
        except Exception:
            pass
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("edits", help="edits JSON: {source, ops[], backup}")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    try:
        edits = json.loads(Path(args.edits).read_text(encoding="utf-8"))
        source = Path(edits.get("source") or edits.get("target"))
        if not source.is_file():
            raise ValueError("source SVG not found: " + str(source))
        if source.suffix.lower() != ".svg":
            raise ValueError(
                "source is not an editable SVG (" + str(source) + ", suffix '" + source.suffix +
                "'). This script only does source-preserving edits on SVG. For a PNG/PDF-only original, "
                "extract every entity/relation/step into diagram-ir.json and redraw via plan_diagram.py + "
                "render_diagram.py instead, then record that choice in change_records.")
        outdir = Path(args.outdir); outdir.mkdir(parents=True, exist_ok=True)
        before_hash = _sha256(source)
        backup = outdir / (source.stem + "-before" + source.suffix)
        shutil.copy2(source, backup)

        tree = ET.parse(source)
        root = tree.getroot()
        log = []
        for i, op in enumerate(edits.get("ops", [])):
            status, detail = _apply_op(root, op)
            entry = {"op": op.get("op"), "selector": op.get("selector"),
                     "reason": op.get("reason", ""), "basis": op.get("basis", ""),
                     "status": status, "detail": detail}
            log.append(entry)
            if status == "fail":
                raise ValueError("op %d failed: %s" % (i, detail))

        edited = outdir / source.name
        tree.write(edited, encoding="utf-8", xml_declaration=True)
        after_hash = _sha256(edited)
        previews = _convert(edited, outdir, args.dpi)

        report = {"status": "ok", "source": str(source), "backup": str(backup),
                  "edited": str(edited), "before_sha256": before_hash,
                  "after_sha256": after_hash, "ops_count": len(log),
                  "ops": log, "previews": previews,
                  "note": "only the listed ops changed; untouched elements are preserved"}
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": "ok", "edited": str(edited), "ops": len(log),
                          "png": bool(previews["png"]), "pdf": bool(previews["pdf"])}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(type(exc).__name__ + ": " + str(exc))
        Path(args.report).write_text(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
