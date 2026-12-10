"""render_diagram.py — draw the validated IR/layout once and export SVG+PNG+PDF(+PPTX).

The IR is the single source of truth. Matplotlib is the deterministic first
renderer (SVG, PNG, PDF from one figure so they cannot drift); the SVG is then
post-processed into named layers (frame/entities/relations/steps/title/legend)
with the FULL IR embedded in <metadata>, and a conversion chain (rsvg-convert /
cairosvg / inkscape) re-derives font-embedded PNG/PDF where available, with the
matplotlib files kept as the deterministic fallback. Chart figures (figure_kind
== "chart") are drawn from data_encoding with per-series/per-point gids.
A best-effort editable PPTX is emitted when python-pptx is importable.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Patch
from matplotlib import font_manager

from diagram_ir import load_ir

KIND_STYLE = {
    "material":   {"color": "#1f4e79", "linestyle": "-",  "label": "material flow"},
    "energy":     {"color": "#d35400", "linestyle": "--", "label": "energy"},
    "information":{"color": "#1e8449", "linestyle": ":",  "label": "information"},
    "mechanical": {"color": "#555555", "linestyle": "-.", "label": "mechanical"},
    "control":    {"color": "#6c3483", "linestyle": "--", "label": "control"},
    "data":       {"color": "#0e7c7b", "linestyle": ":",  "label": "data"},
}
ENTITY_FACE = "#eaf2f8"
ENTITY_EDGE = "#1f4e79"
PARAM_COLOR = "#7a3b00"
CHART_COLORS = ["#1f4e79", "#d35400", "#1e8449", "#6c3483", "#b03a2e", "#0e7c7b", "#7d6608", "#555555"]

LAYER_PREFIX = {
    "layer-frame": ("patch_1",),
    "layer-entities": ("entity-", "label-"),
    "layer-annotations": ("annotation-",),
    "layer-relations": ("relation-", "relation-label-"),
    "layer-steps": ("step-",),
    "layer-title": ("title",),
    "layer-legend": ("legend_",),
    "layer-chart": ("chart-series-", "chart-point-"),
}


def configure_fonts():
    cjk_candidates = ["Noto Sans CJK SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei",
                      "Source Han Sans SC", "SimHei", "Microsoft YaHei",
                      "PingFang SC", "Arial Unicode MS", "SimSun"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    cjk = next((c for c in cjk_candidates if c in available), None)
    sans = ([cjk, "DejaVu Sans"] if cjk else ["DejaVu Sans"])
    matplotlib.rcParams["font.sans-serif"] = sans
    matplotlib.rcParams["axes.unicode_minus"] = False
    matplotlib.rcParams["pdf.fonttype"] = 42  # embed TrueType fonts in PDF
    matplotlib.rcParams["svg.fonttype"] = "none"  # keep editable <text>, not outlined paths
    return cjk, sorted(available)


def _draw_entities(ax, layout):
    params = {}
    for p in layout.get("parameters") or []:
        params.setdefault(p["attach_to"], []).append(p)
    for e in layout["entities"]:
        box = FancyBboxPatch((e["x"], e["y"]), e["w"], e["h"],
                             boxstyle="round,pad=0.02", linewidth=1.2,
                             facecolor=ENTITY_FACE, edgecolor=ENTITY_EDGE,
                             gid="entity-" + e["id"])
        ax.add_patch(box)
        attached = params.get(e["id"], [])[:2]
        if not attached:
            ax.text(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2, e["label"],
                    ha="center", va="center", fontsize=10, wrap=True,
                    gid="label-" + e["id"])
            continue
        # Keep the part name on top and carry the source numbers underneath, so a
        # parameter stays attached to the part it describes instead of floating.
        ax.text(e["x"] + e["w"] / 2, e["y"] + e["h"] * 0.64, e["label"],
                ha="center", va="center", fontsize=10, wrap=True,
                gid="label-" + e["id"])
        for k, prm in enumerate(attached):
            text = f"{prm['label']} {prm['value']:g} {prm['unit']}".strip()
            ax.text(e["x"] + e["w"] / 2, e["y"] + e["h"] * (0.30 - 0.20 * k), text,
                    ha="center", va="center", fontsize=8, color=PARAM_COLOR,
                    gid="annotation-" + prm["id"])


def _seg_hits_rect(p, q, rect, pad=0.03):
    """True when the axis-aligned segment p->q passes through rect."""
    (x1, y1), (x2, y2) = p, q
    bx, by, bw, bh = rect
    bx0, by0, bx1, by1 = bx + pad, by + pad, bx + bw - pad, by + bh - pad
    if abs(y1 - y2) < 1e-9 and abs(x1 - x2) < 1e-9:
        return False
    if abs(y1 - y2) < 1e-9:          # horizontal leg
        if not (by0 <= y1 <= by1):
            return False
        lo, hi = min(x1, x2), max(x1, x2)
        return hi > bx0 and lo < bx1
    if abs(x1 - x2) < 1e-9:          # vertical leg
        if not (bx0 <= x1 <= bx1):
            return False
        lo, hi = min(y1, y2), max(y1, y2)
        return hi > by0 and lo < by1
    return False


def _polyline_points(r, layout):
    """Explicit waypoints when given, otherwise a straight connector.

    Automatic elbows were tried and removed: on real apparatus layouts they turn
    readable straight flows into plumbing that shares corridors with other edges,
    which reads worse than a plain diagonal.
    """
    if isinstance(r.get("waypoints"), list) and len(r["waypoints"]) >= 2:
        return [(float(p[0]), float(p[1])) for p in r["waypoints"]]
    return [(r["x1"], r["y1"]), (r["x2"], r["y2"])]


def _draw_relations(ax, layout):
    for r in layout["relations"]:
        style = KIND_STYLE.get(r["kind"], KIND_STYLE["material"])
        arrowstyle = "<|-|>" if r["direction"] == "bidirectional" else ("<|-" if r["direction"] == "reverse" else "-|>")
        pts = _polyline_points(r, layout)
        simple = r["direction"] in ("bidirectional", "reverse") or len(pts) == 2
        if simple:
            # one straight arrow keeps both heads for bid/反向 edges
            arr = FancyArrowPatch(pts[0], pts[-1], arrowstyle=arrowstyle, mutation_scale=16,
                                  color=style["color"], linestyle=style["linestyle"], linewidth=1.6,
                                  shrinkA=4, shrinkB=4, gid="relation-" + r["id"])
            ax.add_patch(arr)
        else:
            # orthogonal / waypoint polyline: body as a line, arrowhead on the last leg
            ax.plot([p[0] for p in pts], [p[1] for p in pts], color=style["color"],
                    linestyle=style["linestyle"], linewidth=1.6, solid_capstyle="butt",
                    zorder=1, gid="relation-" + r["id"])
            arr = FancyArrowPatch(pts[-2], pts[-1], arrowstyle=arrowstyle, mutation_scale=16,
                                  color=style["color"], linestyle=style["linestyle"], linewidth=1.6,
                                  shrinkA=0, shrinkB=4, gid="relation-head-" + r["id"])
            ax.add_patch(arr)
        if r.get("label"):
            mid_x = sum(p[0] for p in pts) / len(pts)
            mid_y = sum(p[1] for p in pts) / len(pts)
            ax.text(mid_x, mid_y + 0.08, r["label"], fontsize=8, ha="center", va="bottom",
                    color=style["color"], gid="relation-label-" + r["id"])


def _draw_steps(ax, layout):
    for s in layout["steps"]:
        x, y, w, h = s["x"], s["y"], s["w"], s["h"]
        ax.text(x + 0.06, y + h - 0.06, str(s["number"]), fontsize=11, fontweight="bold",
                ha="left", va="top", color="#b03a2e", gid="step-" + str(s["id"]))


def _draw_legend(ax, layout, canvas):
    leg = layout["legend"]
    if leg["entries"]:
        handles = []
        for ent in leg["entries"]:
            style = KIND_STYLE.get(ent.get("key"), {"color": "#333", "linestyle": "-"})
            handles.append(Patch(facecolor="none", edgecolor=style["color"], label=ent.get("label", ent.get("key"))))
        if handles:
            leg_obj = ax.legend(handles=handles, loc="lower center",
                                bbox_to_anchor=(0.5, 0.004),
                                ncol=min(len(handles), 4), frameon=False, fontsize=8)
            leg_obj.set_title("")


def _draw_chart(ax, ir, canvas):
    """Bar / line / scatter from data_encoding; every series and point gets a gid."""
    data = ir.get("data_encoding", [])
    chart_type = (ir.get("chart_type") or "bar").lower()
    n_series = len(data)
    bar_width = 0.8 / max(1, n_series)
    all_labels = data[0].get("x_labels") if data else None
    for si, d in enumerate(data):
        series = d.get("series", f"series-{si}")
        points = d.get("points", [])
        xs = list(range(1, len(points) + 1))
        color = CHART_COLORS[si % len(CHART_COLORS)]
        if chart_type in ("line", "scatter"):
            marker = "o" if chart_type == "scatter" else None
            line, = ax.plot(xs, points, color=color, marker=marker, linewidth=1.6,
                            gid=f"chart-series-{si}")
            for xi, val in zip(xs, points):
                ax.text(xi, float(val), f"{val:g}", fontsize=7, ha="center", va="bottom",
                        color=color, gid=f"chart-point-{si}-{xi}")
        else:  # bar (grouped)
            offset = (si - (n_series - 1) / 2) * bar_width
            xpos = [x + offset for x in xs]
            bars = ax.bar(xpos, points, width=bar_width, color=color,
                          label=series, gid=f"chart-series-{si}")
            for xi, val in zip(xpos, points):
                ax.text(xi, float(val), f"{val:g}", fontsize=7, ha="center", va="bottom",
                        color="#333333", gid=f"chart-point-{si}-{int(round(xi))}")
    if all_labels:
        ax.set_xticks(list(range(1, len(all_labels) + 1)))
        ax.set_xticklabels(all_labels, fontsize=8, rotation=0)
    ax.set_xlim(0.4, len(points) + 0.6 if data else 1)
    # headroom above the tallest value so its printed label is never clipped
    peak = 0.0
    for d in data:
        for val in d.get("points", []):
            try:
                peak = max(peak, float(val))
            except (TypeError, ValueError):
                pass
    ax.set_ylim(0, peak * 1.18 if peak > 0 else 1.0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(labelsize=8)


def _postprocess_svg(svg_path, ir, cjk_font):
    """Add named layers + embed the FULL IR as <metadata> (no re-render)."""
    tree = ET.parse(svg_path)
    root = tree.getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    ET.register_namespace("", "http://www.w3.org/2000/svg")

    # locate the group that holds all our gid elements (axes_1)
    container = None
    for g in root.iter("{http://www.w3.org/2000/svg}g"):
        if g.get("id") == "axes_1":
            container = g
            break
    if container is None:
        container = root

    # group elements by layer, in document order, then re-home them
    layer_groups = {}
    for child in list(container):
        gid = child.get("id") or ""
        layer = None
        for lname, prefixes in LAYER_PREFIX.items():
            if any(gid.startswith(p) for p in prefixes):
                layer = lname
                break
        if layer:
            layer_groups.setdefault(layer, []).append(child)
            container.remove(child)
    for lname in ("layer-frame", "layer-entities", "layer-annotations", "layer-relations",
                  "layer-steps", "layer-title", "layer-legend", "layer-chart"):
        members = layer_groups.get(lname)
        if not members:
            continue
        lg = ET.SubElement(container, "{http://www.w3.org/2000/svg}g")
        lg.set("id", lname)
        for child in members:
            lg.append(child)

    # full IR metadata (self-contained, re-runnable)
    payload = {"schema": ir.get("schema"), "figure_id": ir.get("figure_id"),
               "figure_kind": ir.get("figure_kind"), "cjk_font": cjk_font,
               "ir": ir}
    meta_text = json.dumps(payload, ensure_ascii=False)
    meta_text = meta_text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # remove any existing metadata then insert the new one right after <svg ...>
    for old in root.findall("{http://www.w3.org/2000/svg}metadata"):
        root.remove(old)
    meta_el = ET.Element("{http://www.w3.org/2000/svg}metadata")
    meta_el.set("id", "ir-embed")
    meta_el.text = meta_text
    root.insert(0, meta_el)
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)


def _conversion_chain(svg_path, png_path, pdf_path, dpi):
    """Re-derive font-embedded PNG/PDF via dedicated converters; matplotlib stays the fallback."""
    used = {"png": "matplotlib", "pdf": "matplotlib"}
    # rsvg-convert
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        try:
            p = subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-f", "png",
                                str(svg_path), "-o", str(png_path)],
                               capture_output=True, timeout=120)
            if p.returncode == 0 and Path(png_path).stat().st_size > 200:
                used["png"] = "rsvg-convert"
            p2 = subprocess.run([rsvg, "-f", "pdf", str(svg_path), "-o", str(pdf_path)],
                                capture_output=True, timeout=120)
            if p2.returncode == 0 and Path(pdf_path).stat().st_size > 200:
                used["pdf"] = "rsvg-convert"
        except (OSError, subprocess.TimeoutExpired):
            pass
    if used["png"] == "matplotlib" or used["pdf"] == "matplotlib":
        try:
            import cairosvg  # noqa: F401
            if used["png"] == "matplotlib":
                cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), dpi=dpi)
                used["png"] = "cairosvg"
            if used["pdf"] == "matplotlib":
                cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
                used["pdf"] = "cairosvg"
        except Exception:
            pass
    if used["png"] == "matplotlib" or used["pdf"] == "matplotlib":
        inkscape = shutil.which("inkscape")
        if inkscape:
            try:
                if used["png"] == "matplotlib":
                    p = subprocess.run([inkscape, str(svg_path), "-d", str(dpi), "-o", str(png_path)],
                                       capture_output=True, timeout=180)
                    if p.returncode == 0 and Path(png_path).stat().st_size > 200:
                        used["png"] = "inkscape"
                if used["pdf"] == "matplotlib":
                    p = subprocess.run([inkscape, str(svg_path), "-A", str(pdf_path)],
                                       capture_output=True, timeout=180)
                    if p.returncode == 0 and Path(pdf_path).stat().st_size > 200:
                        used["pdf"] = "inkscape"
            except (OSError, subprocess.TimeoutExpired):
                pass
    return used


def _export_pptx(ir, layout, outdir, prefix):
    """Best-effort editable PPTX mirror of the diagram (python-pptx optional)."""
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except Exception as exc:
        return {"pptx": None, "reason": f"python-pptx unavailable: {exc}"}
    try:
        prs = Presentation()
        prs.slide_width = Inches(layout["canvas"]["width_in"])
        prs.slide_height = Inches(layout["canvas"]["height_in"])
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        # title
        tb = slide.shapes.add_textbox(Inches(0.4), Inches(0.15), Inches(layout["canvas"]["width_in"] - 0.8), Inches(0.5))
        tb.text_frame.text = layout["title"]["text"]
        # entities as editable text boxes
        for e in layout["entities"]:
            box = slide.shapes.add_textbox(Inches(e["x"]), Inches(e["y"]), Inches(e["w"]), Inches(e["h"]))
            tf = box.text_frame; tf.word_wrap = True
            tf.text = e["label"]
            tf.paragraphs[0].font.size = __import__("pptx.util", fromlist=["Pt"]).Pt(10)
        pptx = outdir / (prefix + ".pptx")
        prs.save(str(pptx))
        return {"pptx": str(pptx), "bytes": pptx.stat().st_size}
    except Exception as exc:
        return {"pptx": None, "reason": str(exc)}


def draw(ir, layout, out_svg, out_png, out_pdf, dpi=300, pptx=False):
    cjk, all_fonts = configure_fonts()
    canvas = layout["canvas"]
    fig, ax = plt.subplots(figsize=(canvas["width_in"], canvas["height_in"]))
    title = layout["title"]

    if ir.get("figure_kind") == "chart":
        # title above the data axes; ticks stay visible so category labels render
        max_title_chars = max(24, int((canvas["width_in"] - 1.0) / 0.12))
        ax.set_title("\n".join(textwrap.wrap(title["text"], max_title_chars)),
                     fontsize=13, fontweight="bold", loc="center", gid="title")
        _draw_chart(ax, ir, canvas)
    else:
        ax.set_xlim(0, canvas["width_in"])
        ax.set_ylim(0, canvas["height_in"])
        ax.axis("off")
        max_title_chars = max(24, int((canvas["width_in"] - 1.4) / 0.14))
        title_text = "\n".join(textwrap.wrap(title["text"], max_title_chars))
        ax.text(title["x"], title["y"], title_text, fontsize=14, fontweight="bold",
                va="top", ha="center", gid="title")
        _draw_entities(ax, layout)
        _draw_relations(ax, layout)
        _draw_steps(ax, layout)
        _draw_legend(ax, layout, canvas)

    fig.tight_layout()
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=dpi)
    fig.savefig(out_pdf, format="pdf")
    plt.close(fig)

    _postprocess_svg(out_svg, ir, cjk)
    converters = _conversion_chain(out_svg, out_png, out_pdf, dpi)
    pptx_result = _export_pptx(ir, layout, Path(out_svg).parent, Path(out_svg).stem) if pptx else None

    return {"svg": out_svg, "png": out_png, "pdf": out_pdf,
            "cjk_font": cjk, "font_embedded_pdf": True, "pdf_fonttype": 42,
            "png_converter": converters["png"], "pdf_converter": converters["pdf"],
            "layers": [l for l in LAYER_PREFIX if f'id="{l}"' in Path(out_svg).read_text(encoding="utf-8")],
            "pptx": pptx_result, "canvas": canvas, "dpi": dpi}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ir")
    ap.add_argument("layout")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--prefix", default="diagram")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--pptx", action="store_true", help="also emit an editable PPTX mirror")
    args = ap.parse_args()
    try:
        ir = load_ir(args.ir)
        layout = load_ir(args.layout)
        outdir = Path(args.outdir); outdir.mkdir(parents=True, exist_ok=True)
        svg = outdir / (args.prefix + ".svg")
        png = outdir / (args.prefix + ".png")
        pdf = outdir / (args.prefix + ".pdf")
        result = draw(ir, layout, str(svg), str(png), str(pdf), args.dpi, args.pptx)
        result["status"] = "ok"
        (outdir / "render-report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": "ok", "svg": str(svg), "png": str(png), "pdf": str(pdf),
                          "cjk_font": result["cjk_font"], "png_converter": result["png_converter"],
                          "layers": result["layers"], "pptx": bool((result.get("pptx") or {}).get("pptx"))}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(type(exc).__name__ + ": " + str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
