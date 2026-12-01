#!/usr/bin/env python3
"""
Script: perturbation_profile_pptx.py
Purpose: Editable "<GENE> perturbation profile" slide (.pptx -> Google Slides)
         in the team template: therapeutic hypothesis, a five-point ribbon
         (complete LoF -> one functional copy -> reduced expression -> wild
         type -> increased expression) and the evidence under each point.
Author: Isaac (with Claude Code)
Date: 2026-11-27
Dependencies: Workshop image + python-pptx 1.0.2 (PYTHONPATH); ribbon_plot_pptx.py (same dir)

Usage:
    python perturbation_profile_pptx.py --profile-dir .../safety_workflow/OXTR \
        --lof-evidence <gene>_lof_evidence_<date>.json --literature <gene>_literature.tsv \
        --hypothesis up --out-dir <DATA_DIR>/OXTR [--items <edited items TSV>]

Inputs:
    --profile-dir   safety profile (expression columns: 07_report concerns)
    --lof-evidence  JSON from fetch_lof_evidence.py (gnomAD, OMIM, MGI, DAL VSAS)
    --literature    hand-curated TSV: column, pmid, finding, vs_agonism, source
                    (column = mouse_ko | ko_human | het | human; "human" = other human
                    evidence, e.g. trials, kept for the record but not drawn)
    --hypothesis    up (agonism / upregulation) or down (antagonism / downregulation)
"""

import argparse
import re
import json
import math
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ribbon_plot_pptx import (BLACK, BLUE, GREY, NAVY, RED, WHITE, add_box, add_line,  # noqa: E402
                              add_run, blend, build_items, dot, estimate_lines)

GREEN = RGBColor(0x6A, 0xA8, 0x4F)
SUP = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
WT_POS = 0.79   # wild type sits right of centre, as in the template
ANCHORS = [("Complete loss\nof function", 0.08), ("One functional\ncopy", 0.33),
           ("Reduced\nexpression", 0.56), ("Wild type", WT_POS), ("Increased\nexpression", 0.94)]


def fmt_p(mlog10p):
    p = 10 ** -mlog10p
    e = math.floor(math.log10(p))
    return f"{p / 10 ** e:.1f}×10{str(e).translate(SUP)}"


def colour_at(t):
    if t < WT_POS:
        return blend(NAVY, WHITE, (t / WT_POS) ** 1.3)
    return blend(WHITE, RED, (t - WT_POS) / (1 - WT_POS))


def link_run(par, text, url, size, **kw):
    r = add_run(par, text, size, colour=RGBColor(0x11, 0x55, 0xCC), **kw)
    r.hyperlink.address = url
    r.font.underline = True
    return r


def textbox(slide, x, y, w, h):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for side in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{side}", Inches(0.05))
    return tf


def paragraphs(tf, blocks, size, first=True, align=PP_ALIGN.LEFT, space=4):
    """blocks: list of paragraphs, each a list of (text, kwargs); kwargs may carry url."""
    for i, parts in enumerate(blocks):
        p = tf.paragraphs[0] if (first and i == 0) else tf.add_paragraph()
        p.alignment = align
        if i:
            p.space_before = Pt(space)
        for text, kw in parts:
            kw = dict(kw)
            url = kw.pop("url", None)
            (link_run(p, text, url, size, **kw) if url else add_run(p, text, size, **kw))


def cite(source):
    """'van der Velden et al. 2022 J Biol Chem' -> 'van der Velden et al. 2022'."""
    m = re.match(r"^(.*?\b(?:19|20)\d{2})\b", str(source))
    return m.group(1) if m else str(source)


def fit(blocks, w, h, start=11.0, floor=6.5, margin=0.85):
    plain = ["".join(t for t, _ in parts) for parts in blocks]
    size = start
    while size > floor and estimate_lines(plain, w - 0.1, size) * size * 1.3 / 72 > margin * h:
        size -= 0.5
    return size


def ribbon(slide, x, y, w, h, n=80):
    grp = slide.shapes.add_group_shape()
    sw = w / n
    for i in range(n):
        s = grp.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x + i * sw), Inches(y), Inches(sw + 0.01), Inches(h))
        s.fill.solid()
        s.fill.fore_color.rgb = colour_at((i + 0.5) / n)
        s.line.fill.background()
        s.shadow.inherit = False
    grp.name = "Ribbon"
    fr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    fr.fill.background()
    fr.line.color.rgb = BLACK
    fr.line.width = Pt(1)
    fr.shadow.inherit = False
    xs = {}
    for label, t in ANCHORS:
        ax = x + t * w
        xs[label] = ax
        wt = label == "Wild type"
        dark = t < 0.45 or t > 0.9
        bw = 2.2 if wt else 1.8
        tf = textbox(slide, ax - bw / 2, y, bw, h)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        for j, line in enumerate(label.split("\n")):
            p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
            p.alignment = PP_ALIGN.CENTER
            add_run(p, line, 20 if wt else 11, bold=wt,
                    colour=RGBColor(0xFF, 0xFF, 0xFF) if dark else BLACK)
        # Dot - line - dot below each anchor, as in the template
        dot(slide, ax, y + h + 0.03)
        add_line(slide, ax, y + h + 0.03, ax, y + h + 0.3, width=1.5)
        dot(slide, ax, y + h + 0.3)
    return xs


def trait_blocks(items, align_note, gene="", n_pqtl=0):
    """Binary traits (plain), quantitative traits (italic), as comma lists with markers."""
    blocks = []
    for outcome, italic, title in [("Case-control", False, "Binary traits"),
                                   ("Quantitative", True, "Quantitative traits")]:
        sub = items[items.outcome == outcome].sort_values(["genome_wide", "label"], ascending=[False, True])
        parts = [(f"{title}: ", {"bold": True})]
        if sub.empty:
            parts.append(("none", {"italic": True, "colour": GREY}))
        for i, (_, it) in enumerate(sub.iterrows()):
            # Blue (follow-up) is applied by hand on the slide; only the key line is drawn
            c = BLACK
            parts.append((it.label, {"italic": italic, "colour": c}))
            if it.genome_wide:
                parts.append(("*", {"colour": c, "superscript": True}))
            if i < len(sub) - 1:
                parts.append((", ", {"italic": italic}))
        blocks.append(parts)
    blocks.append([("pQTLs: ", {"bold": True}),
                   (f"no {gene} pQTL signal in the window" if not n_pqtl else
                    f"{n_pqtl} {gene} pQTL analyses with a signal; traits above include pQTL colocalisations",
                    {"italic": True, "colour": GREY})])
    return blocks


def draw(gene, items, lof, lit, hypothesis, out, n_pqtl=0):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    show = items[items.show.astype(str).str.upper().isin(["TRUE", "1", "YES"])]

    # --- Title and therapeutic hypothesis
    tf = textbox(s, 0.4, 0.2, 7.2, 0.9)
    p = tf.paragraphs[0]
    add_run(p, gene, 34, italic=True)
    add_run(p, " perturbation profile", 34)
    up = hypothesis == "up"
    tf = textbox(s, 7.6, 0.25, 4.6, 0.8)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.RIGHT
    add_run(p, "Therapeutic hypothesis:  ", 15, bold=True)
    add_run(p, "Upregulation (agonism)" if up else "Downregulation (antagonism)", 15, bold=True)
    arr = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW if up else MSO_SHAPE.LEFT_ARROW,
                             Inches(12.25), Inches(0.33), Inches(0.7), Inches(0.28))
    arr.fill.solid()
    arr.fill.fore_color.rgb = GREEN
    arr.line.fill.background()
    arr.shadow.inherit = False

    # --- Ribbon
    rx, ry, rw, rh = 0.5, 1.2, 12.3, 0.8
    xs = ribbon(s, rx, ry, rw, rh)
    top = ry + rh + 0.45

    g = lof["gnomad"]
    v = lof["vsas"]
    con = g["constraint"]

    # --- Column 1: complete loss of function (human + mouse)
    c1x, c1w = 0.35, 2.95
    omim = lof["omim"]
    gene_omim = [e for e in omim if e.get("is_gene_entry")] or omim[:1]
    pheno_omim = [e for e in omim if not e.get("is_gene_entry", True)]
    nhom = g["plof_homozygotes"]
    hom_txt = (f"no homozygous pLoF carriers in gnomAD v4 (~{g['approx_n_individuals'] / 1000:.0f}k people, incl. UKB exomes) "
               if nhom == 0 else
               f"{nhom} homozygous pLoF carrier{'s' if nhom > 1 else ''} in gnomAD v4 "
               f"(~{g['approx_n_individuals'] / 1000:.0f}k people, incl. UKB exomes) ")
    blocks = [[("Human: ", {"bold": True}), (hom_txt, {}), ("[gnomAD]", {"url": g["url"]})],
              ([(f"No OMIM disease linked to {gene} ", {})] if not pheno_omim else
               [("OMIM disease: ", {"bold": True})] +
               [x for e in pheno_omim for x in ((e["title"].split(";")[0].title() + " ", {}),
                                                (f"[OMIM {e['mim']}] ", {"url": e["url"]}))]) +
              ([(f"[OMIM *{gene_omim[0]['mim']}]", {"url": gene_omim[0]["url"]})] if gene_omim else [])]
    # Human loss-of-function / disease findings curated in the literature table
    # (column "ko_human"; trial results etc. use other column values and stay off this panel)
    human_lof = lit[lit.column == "ko_human"]
    for _, r in human_lof.iterrows():
        blocks.append([(r.finding + f" ({cite(r.source)}) ", {}),
                       (f"[PMID {r.pmid}]", {"url": f"https://pubmed.ncbi.nlm.nih.gov/{r.pmid}/"})])
    h1 = min(1.6 + 0.65 * len(human_lof), 3.0)
    size = fit(blocks, c1w, h1, start=11)
    paragraphs(textbox(s, c1x, top, c1w, h1 + 0.1), blocks, size)

    mouse = lit[lit.column == "mouse_ko"]
    mb = [[("Mouse models  ", {"bold": True}), ("[MGI]", {"url": lof["mgi"]["url"]})]] if lof.get("mgi") else []
    if lof.get("mgi"):
        # Lead with the physiologically central terms; MGI's own order is alphabetical
        prio = ("lactation", "milk", "maternal", "social", "aggress", "weight", "obes", "fat",
                "glucose", "insulin", "cholesterol", "bone")
        terms = [t for t in lof["mgi"]["phenotypes"] if t != "no abnormal phenotype detected"]
        terms.sort(key=lambda t: next((i for i, k in enumerate(prio) if k in t.lower()), len(prio)))
        mb.append([(f"{gene.capitalize()}-/-: ", {"italic": True}), ("; ".join(terms[:10]) + " (MGI)", {})])
    for _, r in mouse.iterrows():
        mb.append([(r.finding + " ", {}), (f"[PMID {r.pmid}]", {"url": f"https://pubmed.ncbi.nlm.nih.gov/{r.pmid}/"})])
    my = top + h1 + 0.15
    mh = 7.5 - my - 0.35
    box = add_box(s, c1x - 0.05, my, c1w + 0.1, mh)
    size = fit(mb, c1w - 0.1, mh - 0.15, start=10, floor=6)
    paragraphs(box.text_frame, mb, size, space=3)

    # --- Column 2: one functional copy (heterozygous LoF)
    c2x, c2w = 3.45, 2.75
    # One name per cohort: UKB appears as several DAL sources (450k PheWAS, bespoke, +G&H)
    canon = {"UKB": "UKB 450k", "UK Biobank": "UKB 450k", "All of Us": "All of Us", "BRaVa": "BRaVa",
             "Genes & Health": "Genes & Health"}
    srcs = []
    for r in v["by_source"]:
        for k, name in canon.items():
            if r["source"].startswith(k) and name not in srcs:
                srcs.append(name)
    ukb = [r for r in v["by_source"] if r["source"] == "UKB WES 450k LoF Burden PheWAS" and r.get("max_allele_count")]
    hits = v.get("hits_p_lt_1e5", [])
    if not hits:
        first = [("No phenotype significantly associated with heterozygous pLoF: ", {"bold": True}),
                 (f"{v['n_plof_tests']:,} burden tests, best P = {fmt_p(v['best_mlog10p'])} "
                  f"({v['best_trait'].lower()}; threshold P < 1×10⁻⁵), across {', '.join(srcs)} (DAL VSAS)", {})]
    else:
        # One line per trait (best test), direction from the burden beta
        seen, parts = set(), []
        for h_ in hits:
            if h_["trait_name"].lower() in seen:
                continue
            seen.add(h_["trait_name"].lower())
            arrow = "" if h_.get("beta") is None else ("↑" if h_["beta"] > 0 else "↓")
            ac = f", {int(h_['allele_count'])} alleles" if h_.get("allele_count") else ""
            parts.append(f"{h_['trait_name']} {arrow} (P = {fmt_p(h_['mlog10p'])}; {h_['source']}{ac})")
        first = [(f"{len(seen)} trait(s) associated with heterozygous pLoF at P < 1×10⁻⁵ ", {"bold": True}),
                 (f"(of {v['n_plof_tests']:,} burden tests; ↑/↓ = trait in carriers): " + "; ".join(parts[:6]), {})]
    het = [first,
           [("Few carriers: ", {"bold": True}),
            ((f"~{int(ukb[0]['max_allele_count'])} pLoF alleles in UKB 450k (n ≈ {ukb[0]['max_n'] / 1000:.0f}k); " if ukb else "")
             + f"{g['plof_allele_count']} across {g['n_hc_plof_variants']} HC pLoF variants in gnomAD v4 ", {}),
            ("[gnomAD]", {"url": g["url"]})],
           [("Not constrained: ", {"bold": True}),
            (f"pLI = {con['pli']:.2f}, LOEUF = {con['oe_lof_upper']:.2f} (o/e LoF = {con['oe_lof']:.2f}); "
             "heterozygous LoF appears tolerated", {})],
           *[[(r.finding + f" ({cite(r.source)}) ", {}),
              (f"[PMID {r.pmid}]", {"url": f"https://pubmed.ncbi.nlm.nih.gov/{r.pmid}/"})]
             for _, r in lit[lit.column == "het"].iterrows()],
           [("Not checked directly: Genebass, AZ PheWAS portal, BRaVa browser (UKB 450k, BRaVa and All of Us "
             "burden results come from the DAL)", {"italic": True, "colour": GREY})]]
    size = fit(het, c2w, 7.5 - top - 0.4, start=11)
    paragraphs(textbox(s, c2x, top, c2w, 7.5 - top - 0.35), het, size, space=6)

    # --- Expression box: reduced (left, ↓) and increased (right, ↑) + inconclusive
    bx, bw = 6.3, 6.6
    bh = 7.5 - top - 0.35
    big = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(bx), Inches(top), Inches(bw), Inches(bh))
    big.adjustments[0] = 0.08
    big.fill.background()
    big.line.color.rgb = BLACK
    big.line.width = Pt(1.25)
    big.shadow.inherit = False
    mixed = show[show.mixed_direction & (show.box != "missense_unknown")]
    missense_only = show[show.box == "missense_unknown"]
    clean = show[~show.mixed_direction & (show.box != "missense_unknown")]
    col_h = bh * (0.72 if (len(mixed) or len(missense_only)) else 0.95)
    cw = (bw - 0.6) / 2
    agon = "agonism" if up else "antagonism"
    for key_, x, align, title, note in [
            ("reduced_up", bx + 0.3, PP_ALIGN.LEFT, "↑ with reduced expression",
             f"(predicted ↓ with {agon})" if up else f"(predicted ↑ with {agon})"),
            ("increased_up", bx + 0.3 + cw, PP_ALIGN.RIGHT, "↑ with increased expression",
             f"(predicted ↑ with {agon})" if up else f"(predicted ↓ with {agon})")]:
        blocks = [[(title + " ", {"bold": True}), (note, {"italic": True, "colour": GREY})]] + \
            trait_blocks(clean[clean.box == key_], align, gene, n_pqtl)
        size = fit(blocks, cw, col_h - 0.2, start=11)
        paragraphs(textbox(s, x, top + 0.1, cw, col_h - 0.1), blocks, size, align=align, space=5)
    add_line(s, bx + 0.15, top + 0.2, bx + 0.15, top + col_h - 0.2, arrow=True, width=1.5)      # ↓ reduced
    add_line(s, bx + bw - 0.15, top + col_h - 0.2, bx + bw - 0.15, top + 0.2, arrow=True, width=1.5)  # ↑ increased
    if len(mixed) or len(missense_only):
        blocks = [[("Inconclusive direction", {"bold": True})]]
        if len(missense_only):
            labs = missense_only.sort_values("label").label.tolist()
            blocks.append([("Missense variants only (direction of effect on receptor unknown): ", {"bold": True}),
                           (", ".join(labs[:25]) + (f" … (+{len(labs) - 25} more)" if len(labs) > 25 else ""), {"italic": True})])
        for _, it in mixed.iterrows():
            blocks.append([(it.label, {"italic": it.outcome == "Quantitative"}),
                           ("*" if it.genome_wide else "", {"superscript": True}),
                           (": " + (str(it.direction_detail) if str(it.direction_detail).strip() not in ("", "nan")
                                    else "direction differs between colocalising QTLs / multi-trait clusters").replace("Inhibition ↑ trait", "reduced expression ↑ trait")
                            .replace("Upregulation ↑ trait", "increased expression ↑ trait"), {"colour": GREY})])
        size = fit(blocks, bw - 0.8, bh - col_h - 0.1, start=10)
        tf = textbox(s, bx + 0.4, top + col_h, bw - 0.8, bh - col_h - 0.05)
        paragraphs(tf, blocks, size, align=PP_ALIGN.CENTER, space=2)
        tf.paragraphs[0].runs[0].font.underline = True

    # --- Key / source
    tf = textbox(s, 0.35, 7.18, 12.6, 0.3)
    paragraphs(tf, [[("* genome-wide significant;  ", {"colour": GREY}), ("blue", {"colour": BLUE}),
                     (" = traits on which a follow-up analysis was performed;  expression direction from eQTL : trait colocalisation "
                      f"(safety profile, DAL {lof['vsas']['release']});  LoF data fetched {lof['fetched'][:10]}",
                      {"colour": GREY})]], 8)
    prs.save(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile-dir", required=True, type=Path)
    ap.add_argument("--lof-evidence", required=True, type=Path)
    ap.add_argument("--literature", required=True, type=Path)
    ap.add_argument("--hypothesis", choices=["up", "down"], default="up")
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--items", type=Path, default=None)
    ap.add_argument("--date", default=date.today().strftime("%Y%m%d"))
    args = ap.parse_args()
    print(f"Run at {datetime.now()} | {vars(args)}")
    gene = args.profile_dir.name
    if args.items:
        items = pd.read_csv(args.items, sep="\t", keep_default_na=False)
    else:
        gene, items = build_items(args.profile_dir)
    for col in ("genome_wide", "followed_up", "mixed_direction"):
        items[col] = items[col].astype(str).str.upper().isin(["TRUE", "1", "YES"])
    lof = json.loads(args.lof_evidence.read_text())
    lit = pd.read_csv(args.literature, sep="\t", dtype=str)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{gene.lower()}_perturbation_profile_{args.date}"
    if not args.items:
        items.to_csv(args.out_dir / f"{stem}_items.tsv", sep="\t", index=False)
    # pQTLs among the QTLs the profile selected (munge metadata dataset_type)
    import glob as _glob
    sel = json.loads((args.profile_dir / "01_coloc_cluster" / "selected_analysis_ids.json").read_text())["qtls"]
    n_pqtl = 0
    for aid in sel:
        f = args.profile_dir / "01_coloc_cluster" / "munge_results" / str(aid) / "metadata.json"
        if f.exists() and json.loads(f.read_text()).get("dataset_type") == "pQTL":
            n_pqtl += 1
    print(f"pQTL analyses with a signal in the window: {n_pqtl}")
    draw(gene, items, lof, lit, args.hypothesis, args.out_dir / f"{stem}.pptx", n_pqtl)
    print("Items:", items.groupby(["box", "mixed_direction"]).size().to_dict())
    print(f"Wrote {args.out_dir / (stem + '.pptx')}")


if __name__ == "__main__":
    main()
