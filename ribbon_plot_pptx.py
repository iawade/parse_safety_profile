#!/usr/bin/env python3
"""
Script: ribbon_plot_pptx.py
Purpose: Build an editable "<GENE> perturbation profile" (ribbon plot) slide
         as .pptx from a gene safety profile. Every element is a native
         PowerPoint shape/text box, so it imports into Google Slides fully
         editable (File > Import slides, or open the .pptx in Drive).
Author: Isaac (with Claude Code)
Date: 2026-11-27
Dependencies: Workshop singularity image + python-pptx 1.0.2 (on PYTHONPATH)

Usage:
    # 1st run: build items from the profile, write slide + items TSV
    python ribbon_plot_pptx.py --profile-dir .../safety_workflow/OXTR --out-dir .../ribbon/OXTR
    # Filter: set show=FALSE in the items TSV (or edit labels/categories), then
    python ribbon_plot_pptx.py --profile-dir ... --out-dir ... --items <edited items TSV>

Inputs (from the safety profile):
    07_report/<GENE>_safety_report.tsv        curated concerns + direction of effect
    02d_concerns/<GENE>_safety_concerns.tsv   per-dataset trait names and categories
    02_concerns/<GENE>_scuba_queue_completed.tsv  traits with a scuba-diver follow-up

Parameters:
    --profile-dir  safety profile directory for one gene (<base>/<GENE>)
    --out-dir      output directory (data directory, not git)
    --items        edited items TSV to draw instead of rebuilding from the profile
    --logo         optional logo PNG for the title
    --date         YYYYMMDD stamp for file names (default: today)
"""

import argparse
import glob
import json
import math
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.util import Inches, Pt

GW = -math.log10(5e-8)
BLACK = RGBColor(0x1A, 0x1A, 0x1A)
BLUE = RGBColor(0x11, 0x55, 0xCC)       # follow-up (scuba-diver) traits
GREY = RGBColor(0x60, 0x60, 0x60)
NAVY = (0x1F, 0x3B, 0x73)               # reduced-expression end of the ribbon
RED = (0xA3, 0x1F, 0x34)                # increased-expression end
WHITE = (0xFF, 0xFF, 0xFF)

# Box keys -> slide headers. "decreased" = reduced expression goes with a lower
# trait value / lower risk; "increased" = reduced expression goes with higher.
BOXES = ["reduced_up", "increased_up", "missense_unknown"]

# DAL phenotype categories are long; shorter slide names (edit freely, or edit
# the 'category' column of the items TSV)
SHORT_CATEGORY = {
    "Neurological and cognitive function and disease": "Neurological & cognitive",
    "Fat metabolism and heart function": "Heart & fat metabolism",
    "Immune function and disease": "Immune",
    "Body composition and obesity": "Body composition",
    "Glucose metabolism and diabetes": "Glucose & diabetes",
    "Blood function and disease": "Blood",
}


# ---------------------------------------------------------------------------
# Building the items table from the profile
# ---------------------------------------------------------------------------
def clean_label(concern, fallback):
    """
    Slide label for a concern. Concerns with an ontology id are named by the
    ontology label (e.g. "large artery stroke (EFO:0005524)"); those without
    are lower-cased trait names, so the dataset's own trait name reads better.
    """
    m = re.match(r"^(.*?)\s*\(([A-Z]+[:_][A-Za-z0-9_]+)\)\s*$", str(concern))
    label = m.group(1) if m else str(fallback)
    return label[:1].upper() + label[1:]


def build_items(profile_dir):
    """
    One row per trait to show on the slide, with its box, outcome type
    (case-control / quantitative), category and markers.

    Direction (from the report): "Inhibition ↑ risk/trait" means lowering the
    gene raises the trait, so reduced expression is linked to an INCREASED
    trait; "Upregulation ↑ risk/trait" means reduced expression is linked to
    a DECREASED trait.
    """
    p = Path(profile_dir)
    gene = p.name
    report = pd.read_csv(p / "07_report" / f"{gene}_safety_report.tsv", sep="\t")
    concerns = pd.read_csv(p / "02d_concerns" / f"{gene}_safety_concerns.tsv", sep="\t")
    done_file = p / "02_concerns" / f"{gene}_scuba_queue_completed.tsv"
    followed_up = set(pd.read_csv(done_file, sep="\t").dataset_name) if done_file.exists() else set()
    print(f"Report concerns: {len(report)} | concern datasets: {len(concerns)} | "
          f"scuba follow-ups: {len(followed_up)}")

    by_ds = concerns.drop_duplicates("dataset_name").set_index("dataset_name")
    # Missense-only concerns are not in 02d; take their trait names/categories from 02b
    mis_file = p / "02b_concerns" / f"{gene}_missense_concerns.tsv"
    if mis_file.exists():
        mis = pd.read_csv(mis_file, sep="\t")
        if len(mis):
            extra = mis.drop_duplicates("dataset_name").set_index("dataset_name")[["trait_name", "trait_category"]]
            by_ds = pd.concat([by_ds, extra[~extra.index.isin(by_ds.index)]])
    # Checked against 02d_concerns: "Inhibition ↑" rows are all direction_of_effect
    # "Reduced Expression" datasets, "Upregulation ↑" all "Increased Expression"
    # "Unknown": concerns raised only by missense variants, whose effect on
    # receptor function (gain vs loss) the workflow cannot infer
    direction_box = {"Inhibition ↑ risk/trait": "reduced_up",
                     "Upregulation ↑ risk/trait": "increased_up",
                     "Inconsistent": "inconsistent",
                     "Unknown": "missense_unknown"}
    unknown = set(report.direction) - set(direction_box)
    assert not unknown, f"Unexpected direction values in report: {unknown}"

    rows = []
    for _, r in report.iterrows():
        datasets = str(r.dataset_names).split(",")
        first = by_ds.loc[datasets[0]] if datasets[0] in by_ds.index else None
        box = direction_box[r.direction]
        mixed = box == "inconsistent"
        if mixed:
            # e.g. "5 of 7 eQTLs: Inhibition ↑ trait" -> place by the majority
            # direction (as the HTML report does) and flag with a dagger
            box = "reduced_up" if "Inhibition" in str(r.direction_detail) else "increased_up"
        def has(col):
            return col in r and pd.notna(r[col]) and str(r[col]).strip() != ""
        evidence = "+".join(k for k, col in [("coloc", "coloc_cluster"), ("mtc", "multi_trait"),
                                            ("missense", "vep_missense"), ("vsas", "vsas")] if has(col))
        rows.append({
            "box": box,
            "mixed_direction": mixed,
            "evidence": evidence,
            "outcome": "Case-control" if r.outcome_model_block == "binary_outcome_model" else "Quantitative",
            "category": first.trait_category if first is not None else "Other",
            "label": clean_label(r.concern, first.trait_name if first is not None else r.concern),
            # The report flags sub-genome-wide concerns as "suggestive only"
            "genome_wide": "suggestive only" not in str(r.notes),
            "followed_up": any(d in followed_up for d in datasets),
            "genetic_support": r.genetic_support,
            "direction_detail": r.direction_detail if pd.notna(r.direction_detail) else "",
            "datasets": r.dataset_names,
            "show": True,
        })
    items = pd.DataFrame(rows)

    out = items
    out["category"] = out.category.fillna("Other").map(lambda c: SHORT_CATEGORY.get(c, c))
    return gene, out


# ---------------------------------------------------------------------------
# Drawing helpers
# ---------------------------------------------------------------------------
def add_run(par, text, size, bold=False, italic=False, colour=BLACK, superscript=False):
    run = par.add_run()
    run.text = text
    f = run.font
    f.size, f.bold, f.italic, f.name = Pt(size), bold, italic, "Arial"
    f.color.rgb = colour
    if superscript:
        run.font._rPr.set("baseline", "30000")
    return run


def add_box(slide, x, y, w, h, outline=True):
    """Rounded rectangle with a top-anchored, wrapping text frame."""
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.adjustments[0] = 0.06
    shp.fill.solid()
    shp.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    shp.line.color.rgb = BLACK if outline else RGBColor(0xFF, 0xFF, 0xFF)
    shp.line.width = Pt(1)
    shp.shadow.inherit = False
    tf = shp.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for side in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{side}", Inches(0.1))
    return shp


def estimate_lines(blocks, width_in, size):
    """Rough wrapped line count, to pick a font size that fits the box."""
    chars_per_line = max(10, width_in * 72 / (size * 0.52))
    return sum(max(1, math.ceil(len(t) / chars_per_line)) for t in blocks)


def fit_size(blocks, width_in, height_in, start=10.0, floor=6.0, margin=0.85):
    """Largest font whose estimated text height uses <= margin of the box."""
    size = start
    while size > floor and estimate_lines(blocks, width_in - 0.25, size) * size * 1.25 / 72 > margin * (height_in - 0.25):
        size -= 0.5
    return size


def group_traits(items):
    """[(outcome, [(category, rows), ...]), ...], biggest categories first, Other last."""
    groups = []
    for outcome in ["Case-control", "Quantitative"]:
        sub = items[items.outcome == outcome]
        if sub.empty:
            continue
        cats = [(cat, g) for cat, g in sub.groupby("category", sort=False)]
        cats.sort(key=lambda cg: (cg[0] == "Other", -len(cg[1])))
        groups.append((outcome, cats))
    return groups


def fill_trait_box(shp, header, sections, width_in, height_in, gene, align=PP_ALIGN.LEFT):
    """
    Header, then for each section ("↑ Increased", "↓ Decreased") a coloured
    sub-header, then per outcome type a bold line and one paragraph per
    category: "Category - trait1, trait2*" (italic traits; * genome-wide;
    † mixed direction across eQTLs; blue = followed up).
    """
    plain = [header]
    built = []
    for title, items in sections:
        groups = group_traits(items)
        built.append((title, groups))
        plain.append(title)
        for outcome, cats in groups:
            plain.append(f"{outcome} traits:")
            plain += [f"{cat} - " + ", ".join(g.label + "*") for cat, g in cats]
        if not groups:
            plain.append("None")
    size = fit_size(plain, width_in, height_in)

    tf = shp.text_frame
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    for part, kind in header_parts(header, gene):
        add_run(p, part, size + 2, bold=True, italic=(kind == "gene"), superscript=(kind == "sup"))
    for title, groups in built:
        p = tf.add_paragraph()
        p.alignment = align
        p.space_before = Pt(size * 1.0)
        add_run(p, title, size + 1, bold=True,
                colour=RGBColor(*RED) if title.startswith("↑") else RGBColor(*NAVY))
        if not groups:
            p = tf.add_paragraph()
            add_run(p, "None", size, italic=True, colour=GREY)
            continue
        for outcome, cats in groups:
            p = tf.add_paragraph()
            p.alignment = align
            p.space_before = Pt(size * 0.3)
            add_run(p, f"{outcome} traits:", size, bold=True)
            for cat, g in cats:
                p = tf.add_paragraph()
                p.alignment = align
                add_run(p, f"{cat} - ", size, bold=True)
                g = g.sort_values(["genome_wide", "label"], ascending=[False, True])
                for i, (_, it) in enumerate(g.iterrows()):
                    # Blue (follow-up) is a manual judgement call; the key explains it
                    colour = BLACK
                    add_run(p, it.label, size, italic=True, colour=colour)
                    marks = ("*" if it.genome_wide else "") + ("†" if it.mixed_direction else "")
                    if marks:
                        add_run(p, marks, size, colour=colour, superscript=True)
                    if i < len(g) - 1:
                        add_run(p, ", ", size, italic=True)


def header_parts(header, gene):
    """Split a header so the gene symbol is italic and '#' is a superscript."""
    out = []
    for tok in re.split(f"({re.escape(gene)}|#)", header):
        if tok == gene:
            out.append((tok, "gene"))
        elif tok == "#":
            out.append((tok, "sup"))
        elif tok:
            out.append((tok, "text"))
    return out


def blend(c1, c2, t):
    return RGBColor(*[round(a + (b - a) * t) for a, b in zip(c1, c2)])


# Ribbon anchors: (label, position along the ribbon 0-1)
RIBBON_ANCHORS = [("Reduced\nexpression", 0.1), ("Wild type", 0.5), ("Increased\nexpression", 0.9)]


def ribbon_colour(t):
    return blend(NAVY, WHITE, t / 0.5) if t < 0.5 else blend(WHITE, RED, (t - 0.5) / 0.5)


def add_ribbon(slide, x, y, w, h, n_strips=60):
    """
    Navy -> white -> red bar as a group of thin rectangles (Google Slides does
    not reliably import gradient fills, but plain shapes import exactly), with
    a label and a dot under each anchor. Returns {label: x position}.
    """
    grp = slide.shapes.add_group_shape()
    sw = w / n_strips
    for i in range(n_strips):
        s = grp.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x + i * sw), Inches(y),
                                 Inches(sw + 0.01), Inches(h))  # slight overlap hides seams
        s.fill.solid()
        s.fill.fore_color.rgb = ribbon_colour((i + 0.5) / n_strips)
        s.line.fill.background()
        s.shadow.inherit = False
    grp.name = "Ribbon (reduced -> increased expression)"
    frame = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    frame.fill.background()
    frame.line.color.rgb = BLACK
    frame.line.width = Pt(0.75)
    frame.shadow.inherit = False
    anchors = {}
    for label, t in RIBBON_ANCHORS:
        ax_ = x + t * w
        anchors[label.replace("\n", " ")] = ax_
        wt = label == "Wild type"
        # White text on the dark ends, black on the pale middle
        colour = RGBColor(0xFF, 0xFF, 0xFF) if (t < 0.22 or t > 0.8) else BLACK
        bw = 2.0 if wt else 1.3
        tb = slide.shapes.add_textbox(Inches(ax_ - bw / 2), Inches(y), Inches(bw), Inches(h))
        tf = tb.text_frame
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.word_wrap = True
        for j, line in enumerate(label.split("\n")):
            par = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
            par.alignment = PP_ALIGN.CENTER
            add_run(par, line, 16 if wt else 9, bold=wt, colour=colour)
        dot(slide, ax_, y + h)
    return anchors


def add_line(slide, x1, y1, x2, y2, arrow=False, width=1.25):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = BLACK
    c.line.width = Pt(width)
    if arrow:
        c.line._get_or_add_ln().append(parse_xml(
            '<a:tailEnd xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" type="triangle"/>'))
    return c


def dot(slide, x, y, d=0.09):
    s = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x - d / 2), Inches(y - d / 2), Inches(d), Inches(d))
    s.fill.solid()
    s.fill.fore_color.rgb = RGBColor(*NAVY)
    s.line.fill.background()
    s.shadow.inherit = False


# ---------------------------------------------------------------------------
# Slide
# ---------------------------------------------------------------------------
def draw_slide(gene, items, out_pptx, logo=None):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    show = items[items.show.astype(str).str.upper().isin(["TRUE", "1", "YES"])]
    print("Items drawn per box:", show.box.value_counts().to_dict())

    # Title
    if logo and Path(logo).exists():
        slide.shapes.add_picture(str(logo), Inches(0.35), Inches(0.3), height=Inches(0.55))
    tb = slide.shapes.add_textbox(Inches(1.0), Inches(0.22), Inches(6.2), Inches(0.75))
    p = tb.text_frame.paragraphs[0]
    add_run(p, gene, 30, italic=True)
    add_run(p, " perturbation profile", 30)

    # Key
    tb = slide.shapes.add_textbox(Inches(6.9), Inches(0.08), Inches(6.3), Inches(1.1))
    tf = tb.text_frame
    tf.word_wrap = True
    key = [[("*", {"superscript": True}), ("  Genome-wide significant traits (P < 5×10", {}), ("-8", {"superscript": True}), (")", {})],
           [("Traits with a follow-up (scuba-diver) analysis are written in ", {}), ("blue", {"colour": BLUE})],
           [("This slide may be an abridged list of ", {}), (gene, {"italic": True}),
            ("-linked traits; see the companion items table for the full list", {})],
           [("†", {"superscript": True}), ("  Direction differs between colocalising eQTLs; placed by the majority", {})],
           [("#", {"superscript": True}), ("Direction of effect from eQTL : trait colocalisation "
                                          "(coloc-cluster / multi-trait coloc)", {})]]
    for i, parts in enumerate(key):
        par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        for text, kw in [("•  ", {})] + parts:
            add_run(par, text, 8, **kw)

    # Ribbon + a connector from each expression anchor into its box
    rx, ry, rw, rh = 0.7, 1.25, 11.9, 0.5
    anchors = add_ribbon(slide, rx, ry, rw, rh)
    top = 2.15
    box_h = 7.5 - top - 0.45   # leave room for the source line
    gap = 0.3
    bw = (rw - gap) / 2
    lx, ix = rx, rx + bw + gap
    for a, bx in (("Reduced expression", lx), ("Increased expression", ix)):
        add_line(slide, anchors[a], ry + rh, anchors[a], top)
    # One colocalisation gives both halves of the picture: a trait raised by
    # reduced expression is lowered by increased expression, and vice versa.
    up_with_reduced = show[show.box == "reduced_up"]
    up_with_increased = show[show.box == "increased_up"]
    specs = [(lx, f"Reduced {gene} expression#", up_with_reduced, up_with_increased),
             (ix, f"Increased {gene} expression#", up_with_increased, up_with_reduced)]
    for x, header, ups, downs in specs:
        shp = add_box(slide, x, top, bw, box_h)
        fill_trait_box(shp, header, [("↑ Increased trait / risk:", ups), ("↓ Decreased trait / risk:", downs)],
                       bw, box_h, gene)

    src = slide.shapes.add_textbox(Inches(10.3), Inches(7.1), Inches(3.0), Inches(0.35))
    add_run(src.text_frame.paragraphs[0], "Source: Genomics safety profile", 8, colour=GREY)
    prs.save(out_pptx)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile-dir", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--items", type=Path, default=None)
    ap.add_argument("--logo", type=Path, default=None)
    ap.add_argument("--date", default=date.today().strftime("%Y%m%d"))
    args = ap.parse_args()
    print(f"Run at {datetime.now()} | args: {vars(args)}")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    gene = args.profile_dir.name
    if args.items:
        items = pd.read_csv(args.items, sep="\t", keep_default_na=False)
        print(f"Using edited items: {args.items} ({len(items)} rows)")
    else:
        gene, items = build_items(args.profile_dir)
    unknown = set(items.box) - set(BOXES)
    assert not unknown, f"Unknown box values: {unknown}"
    if "mixed_direction" not in items:
        items["mixed_direction"] = False
    for col in ("genome_wide", "followed_up", "mixed_direction"):
        items[col] = items[col].astype(str).str.upper().isin(["TRUE", "1", "YES"])

    stem = f"{gene.lower()}_ribbon_plot_{args.date}"
    if not args.items:
        items.to_csv(args.out_dir / f"{stem}_items.tsv", sep="\t", index=False)
    draw_slide(gene, items, args.out_dir / f"{stem}.pptx", args.logo)
    print(f"Wrote {args.out_dir / (stem + '.pptx')}" +
          ("" if args.items else f" and {stem}_items.tsv (edit 'show' to filter)"))


if __name__ == "__main__":
    main()
