# Safety-profile slides: eQTL landscape donut and perturbation profile

Turns a finished **gene safety profile** (from the safety workflow) into editable slides:

| Runner | Output | Needs DAL token |
|---|---|---|
| `01_eqtl_landscape_donut.sh` | "Landscape of *GENE* eQTLs" donut (PNG/PDF), tissue counts, Fisher's test per tissue category, draft slide text | no |
| `02_ribbon_plot_pptx.sh` | simple ribbon slide (reduced ↔ increased expression), `.pptx` | no |
| `03_perturbation_profile.sh` | full perturbation-profile slide in the team template (complete LoF → one copy → reduced → WT → increased expression), `.pptx` | yes |

Every `.pptx` element is a native shape or text box, so the slide imports into Google Slides as fully editable.

## Works on any safety profile
Pass the **path to a gene's profile directory** (the folder containing `07_report/`, `02d_concerns/`, …),
or a gene name together with `PROFILE_BASE`. The gene symbol is taken from the folder name.

```bash
cd <this repo>
bash 00_setup_python_pptx.sh                       # once per user: python-pptx -> ~/.local/share/pptx-pylib

OUT=/data/scratch/project/<partner>/<project>/safety_slides   # where outputs go (required)
P=/data/scratch/project/<partner>/<project>/safety_profiles/safety_workflow

DATA_DIR=$OUT N_TOTAL_EQTL_DATASETS=839 bash 01_eqtl_landscape_donut.sh $P/OXTR
DATA_DIR=$OUT bash 02_ribbon_plot_pptx.sh $P/OXTR
DATA_DIR=$OUT MGI_ID=MGI:109147 HYPOTHESIS=up bash 03_perturbation_profile.sh $P/OXTR   # MYSTRA_API_TOKEN set
# or: DATA_DIR=$OUT PROFILE_BASE=$P bash 03_perturbation_profile.sh OXTR
```

All of these run in seconds to a minute, so the head node is fine.

**To filter a slide:** edit the `show` column (or `label`/`category`) in `<gene>_*_items.tsv`, then rerun with `ITEMS=<that tsv>`.

## Requirements
- The **Workshop image** (pinned `workshop-v0.31.1`; override with `SIF=`), plus **python-pptx 1.0.2**, installed by `00_setup_python_pptx.sh` (it isn't in the image). Override the location with `PPTX_LIB=`.
- **The telsprompter plugin** in your `~/.claude` (for `dalq`, the DAL query helper, and the logo). It's found automatically; override with `DALQ_DIR=`, `LOGO=`.
- **`MYSTRA_API_TOKEN`** in the environment for `03` (DAL VSAS queries). It's never printed (`set +x` around it).
- **Internet access** from the head node for `03`: gnomAD, NCBI E-utilities and the Alliance (MGI) APIs.
- **The background table for `01`**: the genome-wide eQTL landscape (`BACKGROUND=`). It defaults to the BI global landscape table.

## Per-gene inputs you curate (`03`)
- `MGI_ID`: the mouse gene's MGI ID (e.g. `MGI:109147` *Oxtr*, `MGI:99572` *Gcgr*). Check it with
  `curl "https://mygene.info/v3/query?q=symbol:<Mouse>&species=mouse&fields=MGI"`.
- `$DATA_DIR/<GENE>/<gene>_literature.tsv`: columns `column, pmid, finding, vs_agonism, source`.
  `column` is one of `mouse_ko`, `ko_human` (human homozygous LoF / disease), `het`, or `human` (recorded only, not drawn).
  Verify every PMID in PubMed. Write `source` as "Author et al. YEAR Journal".

## What goes on the slides
See `perturbation_profile_methods_<date>.md` (alongside the outputs) for the full methods, the per-gene audit and the checklist. In brief:
- **Expression panel:** every row of `07_report/<GENE>_safety_report.tsv`, placed by its `direction` column:
  `Inhibition ↑` → ↑ with reduced expression; `Upregulation ↑` → ↑ with increased expression;
  `Inconsistent` → inconclusive (with the eQTL tally); `Unknown` (missense-only) → its own group.
- **`*` = genome-wide** at the colocalising variant (the report's `notes` don't contain "suggestive only").
- **Blue (follow-up)** is a manual judgement call, so the scripts never apply it. Only the key line is drawn.
- **LoF panels:** gnomAD v4 (homozygotes, carriers, pLI/LOEUF), NCBI Gene→OMIM links, MGI phenotypes, and DAL VSAS pLoF burden tests (MANE transcript, no p filter; hits at P < 1×10⁻⁵ listed).
- `02` (the simple ribbon) shows only the two expression directions. Missense-only concerns are in its items TSV but aren't drawn.

## Donut methods (`01`)
- **Datasets:** the eQTLs the profile selected (`01_coloc_cluster/selected_analysis_ids.json`; −log10 P > 5 within ±500 kb of the gene), with tissue and best p-value from `munge_results/<id>/metadata.json`.
- **Categories:** ordered regex rules in `eqtl_landscape_donut.py` (`TISSUE_RULES`; first match wins). Unmatched tissues go to "Other" and are listed in the log.
- **Fisher's test:** every category, comparing the gene's signals with all other protein-coding genes in the background table. The text headlines the most significant *enriched* category (excluding "Other") and only calls it an enrichment if it survives Bonferroni correction.
- **Caveats:** the background and the profile can come from different DAL releases, and the background uses its own category rules.

## Files
| File | Role |
|---|---|
| `lib_common.sh` | shared settings: profile resolution, image, python-pptx and dalq locations |
| `00_setup_python_pptx.sh` | one-off python-pptx install |
| `eqtl_landscape_donut.py` | donut, counts, Fisher's test, slide text |
| `ribbon_plot_pptx.py` | trait items from the safety report (shared by `02` and `03`) and the simple ribbon slide |
| `fetch_lof_evidence.py` | gnomAD / OMIM / MGI / DAL VSAS → JSON |
| `perturbation_profile_pptx.py` | team-template slide |
| `logs/analysis-log.txt` | decisions and fixes, with dates |
