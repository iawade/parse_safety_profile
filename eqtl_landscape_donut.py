#!/usr/bin/env python3
"""
Script: eqtl_landscape_donut.py
Purpose: Build the "Landscape of <GENE> eQTLs" slide (tissue-category donut,
         counts table, Fisher's enrichment and draft slide text) from an
         existing gene safety profile, plus the genome-wide eQTL landscape
         background for the enrichment test.
Author: Isaac (with Claude Code)
Date: 2026-11-26
Dependencies: Workshop singularity image (pandas, scipy, matplotlib)

Usage:
    python eqtl_landscape_donut.py \
        --profile-dir  .../safety_workflow/OXTR \
        --background   .../eQTL_survey/Chunks/GlobalLandscapeSummary.GeneSummary.TissueCounts.tsv \
        --out-dir      .../eqtl_landscape/OXTR \
        [--n-total-eqtl-datasets 560] [--focus-category "Brain & Nervous System"]

Inputs (all from the safety profile's 01_coloc_cluster step):
    selected_analysis_ids.json  QTLs with a signal (-log10P > 5) in the gene window
    munge_results/<id>/metadata.json  per-QTL dataset name, tissue (trait_name),
                                      source and region max -log10P
    gene_locus.json             gene name, window and DAL release

Parameters:
    --profile-dir            safety profile directory for one gene (<base>/<GENE>)
    --background             TissueCounts table from the global eQTL landscape
                             (signals per gene x tissue category, all coding genes)
    --out-dir                output directory (data directory, not git)
    --n-total-eqtl-datasets  number of eQTL datasets in the DAL release; enables
                             the "X% of all eQTL datasets" sentence
    --focus-category         category to headline in the text (default: the most
                             significant enriched category, excluding "Other"; all
                             categories are tested and written to *_fisher.tsv)
    --gw-threshold           genome-wide -log10P threshold (default 7.30103, P=5e-8)
    --date                   YYYYMMDD stamp for file names (default: today)
"""

import argparse
import json
import math
import re
import sys
from datetime import date, datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless on the cluster
import matplotlib.pyplot as plt
import pandas as pd
from scipy.stats import fisher_exact

# ---------------------------------------------------------------------------
# Tissue categories
# ---------------------------------------------------------------------------
# Rules are checked in order and the first match wins, so the order matters:
# brain comes first (except kidney, whose "renal cortex" would otherwise match
# "cortex"), and blood comes after cardiovascular. The categories match the
# ones in the global eQTL landscape background, so the donut and the Fisher's
# test use the same groups. Anything unmatched becomes "Other" and is
# printed to the log for review.
TISSUE_RULES = [
    ("Brain & Nervous System",
     r"brain|cerebr|cortex|hippocamp|amygdala|hypothalam|thalamus|pons|medulla|midbrain|"
     r"cerebell|putamen|caudate|striatum|basal ?ganglia|substantia nigra|white matter|"
     r"grey matter|gray matter|frontal|parietal|temporal|occipital|lobe|corpus callosum|"
     r"choroid plexus|spinal cord|nerve|ganglion|neural|neuron|oligodendro|astrocyt|microglia|"
     r"dorsolateral|nucleus accumbens|retina-neur", "kidney|renal|adrenal"),
    ("Urinary", r"kidney|renal|glomerul|tubul|bladder|urin", None),
    ("Muscle", r"muscle|myocyte|myotube|diaphragm", None),
    ("Cardiovascular",
     r"heart|cardiac|atri(al|um)|ventric|myocard|aort|arter|vein|vascular|coronary|endotheli", None),
    ("Blood & Immune",
     r"blood|lymph|spleen|thymus|bone marrow|leukocyte|monocyte|immune|tonsil|b cell|t cell|"
     r"\bnk\b|natural killer|neutrophil|eosinophil|basophil|macrophage|dendritic|pbmc|"
     r"cd4|cd8|cd14|cd16|cd19|platelet|erythro|treg|plasmablast", "plasma pqtl"),
    ("Digestive",
     r"esophag|oesophag|stomach|intestin|colon|rect|duoden|jejun|ileum|cecum|caecum|sigmoid|"
     r"appendix|gastr|gut", None),
    ("Hepatobiliary", r"liver|hepat|gallbladder|bile", None),
    ("Pancreas", r"pancrea|islet", None),
    ("Adipose", r"adipo|fat\b|visceral|subcutaneous", None),
    ("Skin", r"skin|keratinocyte|melanocyte|fibroblast|dermis|epiderm", None),
    ("Endocrine", r"thyroid|adrenal|pituitar|endocrine", None),
    ("Eye", r"eye|retina|lens|cornea|macula", None),
    ("Reproductive",
     r"uter|ovar|testi|prostate|vagin|cervi|placent|endometr|fallopian|sperm|decidua", None),
    ("Respiratory", r"lung|bronch|airway|trachea|nasal|alveol", None),
    ("Breast", r"breast|mammary", None),
    ("Bone & Connective", r"bone|osteo|cartilage|chondro|synovi|tendon", None),
    ("Oral & Salivary", r"saliva|oral|tongue|gingiv", None),
    ("Stem cell", r"ipsc|stem cell|\besc\b|embryonic|cvpc|progenitor cell", None),
]

# Fixed colour per category, so the same tissue has the same colour on every
# gene's slide (pink brain and teal blood, as on the original slide)
CATEGORY_COLOURS = {
    "Brain & Nervous System": "#E78AC3",
    "Blood & Immune": "#66C2A5",
    "Adipose": "#E5C494",
    "Digestive": "#A6761D",
    "Cardiovascular": "#CCEBC5",
    "Muscle": "#BEBADA",
    "Skin": "#4DAF4A",
    "Endocrine": "#999999",
    "Eye": "#A6D854",
    "Reproductive": "#FC8D62",
    "Respiratory": "#FF7F00",
    "Urinary": "#FFFFB3",
    "Hepatobiliary": "#8DA0CB",
    "Pancreas": "#1F78B4",
    "Breast": "#FCCDE5",
    "Bone & Connective": "#D9D9D9",
    "Oral & Salivary": "#80B1D3",
    "Stem cell": "#BC80BD",
    "Other": "#F0F0F0",
}


def assign_tissue_category(trait_name):
    """
    Map an eQTL trait name (e.g. "Brain - Medulla eQTLs") to a tissue category.

    Args:
        trait_name: DAL trait_name of the eQTL dataset (holds the tissue/cell type)

    Returns:
        Category label; "Other" if no rule matches.
    """
    t = trait_name.lower()
    for category, include, exclude in TISSUE_RULES:
        if re.search(include, t) and not (exclude and re.search(exclude, t)):
            return category
    return "Other"


# ---------------------------------------------------------------------------
# Loading the profile
# ---------------------------------------------------------------------------
def load_profile_eqtls(profile_dir):
    """
    Collect the eQTL datasets the safety profile selected for the gene.

    Args:
        profile_dir: <base>/<GENE> safety profile directory

    Returns:
        (locus dict, DataFrame with one row per selected QTL analysis)

    Why the profile and not a fresh DAL query: 01_coloc_cluster already selected
    every QTL with a signal at -log10P > 5 in the gene window (MAF >= 1%,
    INFO >= 0.8), so reusing it keeps the slide consistent with the profile.
    """
    cc = Path(profile_dir) / "01_coloc_cluster"
    locus = json.loads((cc / "gene_locus.json").read_text())
    selected = json.loads((cc / "selected_analysis_ids.json").read_text())
    qtl_ids = [str(i) for i in selected["qtls"]]
    print(f"Selected QTL analyses in profile: {len(qtl_ids)}")

    rows, missing = [], []
    for aid in qtl_ids:
        meta_file = cc / "munge_results" / aid / "metadata.json"
        if not meta_file.exists():
            missing.append(aid)
            continue
        m = json.loads(meta_file.read_text())
        rows.append({k: m.get(k) for k in (
            "analysis_id", "dataset_name", "dataset_type", "trait_name",
            "dataset_source", "gene_id", "n_total_count", "region_max_neg_log10_p_value")})
    # A QTL selected but not munged would silently drop out of the counts
    assert not missing, f"{len(missing)} selected QTLs lack munge metadata, e.g. {missing[:3]}"

    df = pd.DataFrame(rows)
    print("QTL types:", df.dataset_type.value_counts().to_dict())
    assert (df.gene_id == locus["ensembl_gene_id"]).all(), "QTL gene ids differ from the profile gene"
    return locus, df


def summarise_categories(eqtl):
    """Count distinct eQTL datasets per tissue category, largest first."""
    counts = (eqtl.groupby("tissue_category").dataset_name.nunique()
              .sort_values(ascending=False).rename("n_datasets").reset_index())
    counts["pct"] = 100 * counts.n_datasets / counts.n_datasets.sum()
    return counts


def fisher_all_categories(background_file, gene_id):
    """
    For every tissue category: are the gene's eQTL signals in that category more
    (or less) often than those of all other protein-coding genes? Two-sided 2x2
    Fisher's exact test per category, with a Bonferroni threshold across the
    categories tested.

    Both rows come from the background table, so the focus gene and the other
    genes are counted the same way (unique signals per tissue category). The
    donut, in contrast, counts datasets from the profile, with this script's own
    category rules, so the two can differ (e.g. what lands in "Other").
    """
    bg = pd.read_csv(background_file, sep="\t")
    print(f"Background: {bg.Gene_ID.nunique()} genes, {len(bg)} gene x tissue rows")
    focus = bg[bg.Gene_ID == gene_id]
    if focus.empty:
        print(f"WARNING: {gene_id} not in background; Fisher's test skipped")
        return None
    other = bg[bg.Gene_ID != gene_id]
    F, O = int(focus.Count.sum()), int(other.Count.sum())
    rows = []
    for cat in sorted(focus.Tissue.unique()):
        a = int(focus.loc[focus.Tissue == cat, "Count"].sum())
        c = int(other.loc[other.Tissue == cat, "Count"].sum())
        odds_ratio, p = fisher_exact([[a, F - a], [c, O - c]])
        rows.append({"category": cat, "gene_in": a, "gene_out": F - a, "other_in": c, "other_out": O - c,
                     "odds_ratio": float(odds_ratio), "p_value": float(p)})
    res = pd.DataFrame(rows).sort_values("p_value").reset_index(drop=True)
    res["bonferroni_threshold"] = 0.05 / len(res)
    res["significant"] = res.p_value < res.bonferroni_threshold
    print(res.to_string(index=False))
    return res


def pick_focus(res, requested=None):
    """
    The category to headline: the one requested, else the most significant
    ENRICHED category (OR > 1). "Other" is skipped: it is a catch-all whose
    content differs between the donut and the background rules.
    """
    if res is None:
        return None
    if requested:
        hit = res[res.category == requested]
        return hit.iloc[0].to_dict() if len(hit) else None
    enriched = res[(res.odds_ratio > 1) & (res.category != "Other")]
    return enriched.iloc[0].to_dict() if len(enriched) else None


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------
def plot_donut(counts, gene, n_total, out_png, ring_width=0.72, min_label_n=3,
               max_fontsize=8.0, min_fontsize=4.0, fill=0.88):
    """
    Donut of eQTL datasets per tissue category, legend with n per category.

    ring_width is the ring thickness as a fraction of the radius, so the hole
    radius is 1 - ring_width (0.72 -> hole is 28% of the radius).
    Wedges with >= min_label_n datasets get a label inside the ring, rotated
    along the radius like a spoke; smaller wedges are named in the legend only.
    Each label is shrunk (max_fontsize -> min_fontsize) until it fits inside
    its wedge, using at most `fill` of the ring width and of the wedge's chord,
    so no text ever crosses the edge of the wheel.
    """
    colours = [CATEGORY_COLOURS.get(c, "#F0F0F0") for c in counts.tissue_category]
    fig, ax = plt.subplots(figsize=(9, 5.5))
    wedges, _ = ax.pie(counts.n_datasets, colors=colours, startangle=90, counterclock=False,
                       wedgeprops=dict(width=ring_width, edgecolor="white", linewidth=1))
    ax.legend(wedges, [f"{c} (n={n})" for c, n in zip(counts.tissue_category, counts.n_datasets)],
              loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False, fontsize=9)
    ax.set_title(f"$\\it{{{gene}}}$ eQTLs by tissue type: number of datasets with signal = {n_total}",
                 fontweight="bold", fontsize=11)
    ax.set_aspect("equal")
    # Lay the figure out BEFORE measuring labels: text size is in points, so the
    # points-to-data-units scale is only final once the axes have their size.
    # Saving with bbox_inches="tight" afterwards crops but does not rescale.
    fig.tight_layout()
    renderer = fig.canvas.get_renderer()
    px_per_unit = ax.transData.transform((1, 0))[0] - ax.transData.transform((0, 0))[0]

    # Labels sit mid-ring, so they stay centred whatever the ring width
    label_r = 1 - ring_width / 2
    for w, (_, r) in zip(wedges, counts.iterrows()):
        if r.n_datasets < min_label_n:
            continue
        mid = (w.theta1 + w.theta2) / 2 % 360
        ang = math.radians(mid)
        # Space available: along the spoke = the ring width; across the spoke =
        # the wedge's chord at the label's inner edge (the narrowest point).
        # Approximation: the text box is checked at its centre radius.
        half_span = math.radians(w.theta2 - w.theta1) / 2
        inner_r = 1 - ring_width
        max_along = fill * ring_width
        max_across = fill * 2 * max(inner_r + ring_width * (1 - fill) / 2, 1e-6) * math.sin(min(half_span, math.pi / 2))
        # Spoke orientation: text runs along the radius. On the left half the
        # angle is flipped by 180 degrees so the text never reads upside down.
        rotation = mid - 180 if 90 < mid < 270 else mid
        txt = ax.text(label_r * math.cos(ang), label_r * math.sin(ang),
                      f"{r.tissue_category}\n{r.pct:.1f}%", ha="center", va="center",
                      rotation=0, fontsize=max_fontsize, linespacing=1.0)
        # Measure unrotated (width = along the spoke, height = across it), shrink to fit
        size = max_fontsize
        while True:
            txt.set_fontsize(size)
            bb = txt.get_window_extent(renderer)
            along, across = bb.width / px_per_unit, bb.height / px_per_unit
            if (along <= max_along and across <= max_across) or size <= min_fontsize:
                break
            size = max(min_fontsize, size * 0.92)
        if along > max_along or across > max_across:
            # Even the smallest font does not fit: leave it to the legend
            print(f"Label for {r.tissue_category} does not fit; legend only")
            txt.remove()
            continue
        txt.set_rotation(rotation)
        txt.set_rotation_mode("anchor")
    fig.savefig(out_png, dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(out_png.with_suffix(".pdf"), bbox_inches="tight", facecolor="white")
    plt.close(fig)


def fmt_p(p):
    """Format a P value as 6.23x10^-15 for the slide text."""
    if p == 0:
        return "<1x10^-300"
    exp = math.floor(math.log10(p))
    return f"{p / 10 ** exp:.2f}x10^{exp}"


def slide_text(gene, n, n_gw, n_total_db, window_kb, counts, fisher):
    """Draft slide text with the numbers filled in. Check the [brackets] by hand."""
    top = counts.iloc[0]
    second = counts.iloc[1] if len(counts) > 1 else None
    pct_db = (f", corresponding to {100 * n / n_total_db:.1f}% of all eQTL datasets"
              if n_total_db else "")
    lines = [
        f"We identified {n} distinct eQTL datasets with a cis-regulatory signal regulating "
        f"{gene} transcript levels (±{window_kb}Kb of {gene}; -log10P > 5){pct_db}. "
        f"Of the {n} eQTLs, {100 * n_gw / n:.0f}% (n = {n_gw}) are genome-wide significant.",
        "",
        f"{gene} eQTL signals are predominantly detected in {top.tissue_category} "
        f"({top.pct:.1f}%)" + (f" and {second.tissue_category} related tissue types "
                               f"({second.pct:.1f}%)." if second is not None else "."),
        "",
    ]
    if fisher:
        # Only call it an enrichment if it survives Bonferroni across categories
        direction = ("an enrichment" if fisher["significant"] else
                     "a nominal (not multiple-testing significant) enrichment" if fisher["p_value"] < 0.05 else
                     "no significant enrichment, the strongest being")
        lines += [
            f"Compared to all coding genes, {gene} eQTL signals show {direction} in eQTLs from "
            f"{fisher['category']} tissues (OR = {fisher['odds_ratio']:.2f}; "
            f"P_Fisher's = {fmt_p(fisher['p_value'])}).",
            "",
            # eQTL detection follows where eQTL data exists (brain and blood have far
            # more datasets than e.g. breast), not where the gene is expressed, so
            # whether it matches expression has to be checked by hand, not assumed
            f"[CHECK vs HPA: is {gene} expression enriched in {fisher['category']}? If yes: "
            f"\"consistent with {gene}'s enhanced expression in {fisher['category']} tissue (HPA)\". "
            f"If its top-expressing tissues have few eQTL datasets, say that absent eQTLs "
            f"there reflect limited eQTL data, not absent regulation.]",
            "",
        ]
    lines.append(f"**We detect {n} {gene} eQTLs in the Genomics database"
                 + (f", which show enrichment for regulatory variants from {fisher['category']} tissue."
                    if fisher and fisher["significant"] else ".")
                 + "**")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile-dir", required=True, type=Path)
    ap.add_argument("--background", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--n-total-eqtl-datasets", type=int, default=None)
    ap.add_argument("--focus-category", default=None,
                    help="category to headline (default: most significant enriched, not 'Other')")
    ap.add_argument("--gw-threshold", type=float, default=-math.log10(5e-8))
    ap.add_argument("--date", default=date.today().strftime("%Y%m%d"))
    args = ap.parse_args()

    print(f"Run at {datetime.now()} | python {sys.version.split()[0]}")
    print("Arguments:", vars(args))
    args.out_dir.mkdir(parents=True, exist_ok=True)

    locus, qtls = load_profile_eqtls(args.profile_dir)
    gene = locus["gene_name"]
    release = locus["release_context"]["release_id"]
    r = locus["region"]
    # coloc-cluster's window is the gene body +/-500 kb (slightly wider than TSS +/-500 kb)
    window_kb = 500
    print(f"Gene {gene} ({locus['ensembl_gene_id']}) | window chr{r['chromosome']}:{r['start']}-{r['end']} "
          f"| profile DAL release {release}")

    eqtl = qtls[qtls.dataset_type == "eQTL"].copy()
    print(f"eQTL analyses: {len(eqtl)} | distinct eQTL datasets: {eqtl.dataset_name.nunique()}")
    assert len(eqtl) > 0, "No eQTLs selected in this profile"
    # One analysis per gene per eQTL dataset, so analyses and datasets should agree
    assert eqtl.dataset_name.is_unique, "Duplicate eQTL datasets for one gene; dedupe rule needed"

    eqtl["tissue_category"] = eqtl.trait_name.map(assign_tissue_category)
    eqtl["genome_wide"] = eqtl.region_max_neg_log10_p_value >= args.gw_threshold
    unmapped = sorted(eqtl.loc[eqtl.tissue_category == "Other", "trait_name"].unique())
    if unmapped:
        print(f"WARNING: {len(unmapped)} trait names mapped to 'Other' (add a rule?):", unmapped)

    n = eqtl.dataset_name.nunique()
    n_gw = int(eqtl.genome_wide.sum())
    counts = summarise_categories(eqtl)
    print(counts.to_string(index=False))

    fisher_table = fisher_all_categories(args.background, locus["ensembl_gene_id"])
    fisher = pick_focus(fisher_table, args.focus_category)
    print("Headline category:", fisher)

    stem = f"{gene.lower()}_eqtl_landscape_{args.date}"
    eqtl.sort_values(["tissue_category", "region_max_neg_log10_p_value"], ascending=[True, False]) \
        .to_csv(args.out_dir / f"{stem}_datasets.tsv", sep="\t", index=False)
    counts.to_csv(args.out_dir / f"{stem}_tissue_counts.tsv", sep="\t", index=False, float_format="%.2f")
    if fisher_table is not None:
        fisher_table.to_csv(args.out_dir / f"{stem}_fisher.tsv", sep="\t", index=False)
    plot_donut(counts, gene, n, args.out_dir / f"{stem}_donut.png")

    text = slide_text(gene, n, n_gw, args.n_total_eqtl_datasets, window_kb, counts, fisher)
    provenance = (f"\n\n---\nProfile: {args.profile_dir} (DAL release {release})\n"
                  f"Background: {args.background}\n"
                  "Donut/percentages count distinct eQTL datasets from the profile; the Fisher's "
                  "test counts unique signals per tissue category in the background table.\n")
    (args.out_dir / f"{stem}_slide_text.md").write_text(text + provenance)
    print("\n" + text)
    print(f"\nOutputs written to {args.out_dir} with prefix {stem}_")


if __name__ == "__main__":
    main()
