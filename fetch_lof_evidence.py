#!/usr/bin/env python3
"""
Script: fetch_lof_evidence.py
Purpose: Collect the loss-of-function side of a gene's perturbation profile
         (complete LoF / one functional copy columns) from public APIs and the
         DAL, into one JSON for perturbation_profile_pptx.py.
Author: Isaac (with Claude Code)
Date: 2026-11-27
Dependencies: Workshop singularity image (requests, pandas, dal_client); the
              database-query skill's dalq module; MYSTRA_API_TOKEN for the DAL.

Usage:
    python fetch_lof_evidence.py --gene OXTR --mgi-id MGI:109147 \
        --release 1076_2026_09_18T10_08_01 --out <DATA_DIR>/OXTR/oxtr_lof_evidence_<date>.json

Sources:
    gnomAD v4 GraphQL API   LoF constraint (pLI, LOEUF) and HC pLoF carriers / homozygotes
    NCBI E-utilities (OMIM) OMIM entries for the gene symbol (gene + any phenotype entries)
    Alliance API (MGI)      mouse phenotype annotations for the MGI gene id
    DAL VSAS                pLoF burden tests of the MANE transcript: tests, best P,
                            carrier counts per source (UKB 450k, All of Us, BRaVa, ...)
Not automated (no API reachable from the cluster): Genebass, AZ PheWAS portal,
BRaVa browser, PubMed literature -> curate in <gene>_literature.tsv.
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

GNOMAD = "https://gnomad.broadinstitute.org/api"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ALLIANCE = "https://www.alliancegenome.org/api"
def _find_dalq_dir():
    """dalq ships with the database-query skill: use $DALQ_DIR, else the newest
    telsprompter install under the current user's ~/.claude plugin cache."""
    if os.environ.get("DALQ_DIR"):
        return os.environ["DALQ_DIR"]
    import glob
    hits = sorted(glob.glob(os.path.expanduser(
        "~/.claude/plugins/cache/*/genomics-telsprompter/*/skills/database-query/scripts")))
    if not hits:
        sys.exit("ERROR: dalq not found; install the telsprompter plugin or set DALQ_DIR")
    return hits[-1]


DALQ_DIR = _find_dalq_dir()


def gnomad(gene):
    """gnomAD v4 constraint + summed HC pLoF allele counts (exomes + genomes)."""
    q = ('{ gene(gene_symbol: "%s", reference_genome: GRCh38) { gene_id gnomad_constraint '
         '{ pli oe_lof oe_lof_lower oe_lof_upper obs_lof exp_lof } variants(dataset: gnomad_r4) '
         '{ variant_id lof exome { ac an ac_hom } genome { ac an ac_hom } } } }') % gene
    d = requests.post(GNOMAD, json={"query": q}, timeout=120).json()
    assert "errors" not in d, d.get("errors")
    g = d["data"]["gene"]
    lof = [v for v in g["variants"] if v["lof"] == "HC"]

    def tot(field):
        return sum((v[s] or {}).get(field, 0) for v in lof for s in ("exome", "genome"))
    # AN is per-variant; the largest AN (/2) approximates the number of people genotyped
    n_people = max(((v["exome"] or {}).get("an", 0) for v in lof), default=0) // 2 + \
        max(((v["genome"] or {}).get("an", 0) for v in lof), default=0) // 2
    out = {"dataset": "gnomAD v4 (exomes + genomes)", "constraint": g["gnomad_constraint"],
           "n_hc_plof_variants": len(lof), "plof_allele_count": tot("ac"),
           "plof_homozygotes": tot("ac_hom"), "approx_n_individuals": n_people,
           "url": f"https://gnomad.broadinstitute.org/gene/{g['gene_id']}?dataset=gnomad_r4"}
    print("gnomAD:", {k: v for k, v in out.items() if k != "url"})
    return out


def omim(gene):
    """
    OMIM entries linked to the human gene in NCBI Gene (gene -> omim link): the
    gene entry itself plus any curated phenotype (disease) entries. A plain OMIM
    text search is not used: it returns unrelated genes and misses nothing more.
    """
    gid = requests.get(f"{EUTILS}/esearch.fcgi", timeout=60, params={
        "db": "gene", "term": f"{gene}[sym] AND human[orgn]", "retmode": "json"}).json()["esearchresult"]["idlist"][0]
    links = requests.get(f"{EUTILS}/elink.fcgi", timeout=60, params={
        "dbfrom": "gene", "db": "omim", "id": gid, "retmode": "json"}).json()
    ids = sum([l["links"] for l in links["linksets"][0].get("linksetdbs", []) if l["linkname"] == "gene_omim"], [])
    entries = []
    if ids:
        r = requests.get(f"{EUTILS}/esummary.fcgi", timeout=60,
                         params={"db": "omim", "id": ",".join(ids), "retmode": "json"}).json()["result"]
        for i in r["uids"]:
            title = r[i].get("title", "")
            entries.append({"mim": i, "title": title, "is_gene_entry": title.upper().endswith(f"; {gene.upper()}"),
                            "url": f"https://omim.org/entry/{i}"})
    entries.sort(key=lambda e: not e["is_gene_entry"])   # gene entry first
    print("OMIM:", entries)
    return entries


def mgi(mgi_id):
    """Mouse phenotype terms (MGI via the Alliance API)."""
    if not mgi_id:
        return None
    d = requests.get(f"{ALLIANCE}/gene/{mgi_id}/phenotypes", params={"limit": 500}, timeout=120).json()
    terms = sorted({x.get("phenotypeStatement") for x in d.get("results", []) if x.get("phenotypeStatement")})
    print(f"MGI {mgi_id}: {len(terms)} phenotype terms")
    return {"mgi_id": mgi_id, "phenotypes": terms, "url": f"https://www.informatics.jax.org/marker/{mgi_id}"}


VSAS_SQL = """
SELECT a.dataset_source AS source, i.maximum_allele_frequency_inclusive AS max_af,
       count() AS n_tests, max(v.aggregate_allele_count) AS max_allele_count,
       max(v.aggregate_allele_frequency) AS max_af_obs, max(a.sample_total_count) AS max_n,
       max(v.minus_log10_p_value) AS best_mlog10p,
       countIf(v.minus_log10_p_value > 5) AS n_p_lt_1e5,
       argMax(a.trait_name, v.minus_log10_p_value) AS best_trait
FROM transcript_variant_set_analysis v
JOIN transcript_variant_set_analysis_information i ON i.analysis_id = v.analysis_id
JOIN analysis a ON a.analysis_id = v.analysis_id
WHERE v.transcript_variant_set_analysis_flavour_id = 'standard'
  AND i.variant_types = 'loss_of_function'
  AND v.transcript_id IN (SELECT transcript_id FROM ensembl_transcript
                          WHERE ensembl_flavour_id = 'GRCh38.114' AND gene_name = %(gene)s
                            AND is_mane_select_transcript)
GROUP BY source, max_af
ORDER BY n_tests DESC
"""


HITS_SQL = """
SELECT a.trait_name, a.dataset_source AS source, i.maximum_allele_frequency_inclusive AS max_af,
       i.statistical_test AS test, v.minus_log10_p_value AS mlog10p, v.beta, v.aggregate_allele_count AS allele_count
FROM transcript_variant_set_analysis v
JOIN transcript_variant_set_analysis_information i ON i.analysis_id = v.analysis_id
JOIN analysis a ON a.analysis_id = v.analysis_id
WHERE v.transcript_variant_set_analysis_flavour_id = 'standard'
  AND i.variant_types = 'loss_of_function' AND v.minus_log10_p_value > 5
  AND v.transcript_id IN (SELECT transcript_id FROM ensembl_transcript
                          WHERE ensembl_flavour_id = 'GRCh38.114' AND gene_name = %(gene)s
                            AND is_mane_select_transcript)
ORDER BY v.minus_log10_p_value DESC
LIMIT 50
"""


def vsas(gene, release):
    """pLoF burden tests (no p filter) and carrier counts per source, from the DAL."""
    sys.path.insert(0, DALQ_DIR)
    from dalq import q
    df = q(VSAS_SQL, {"gene": gene}, release=release, force=True, quiet=True)
    print(df.to_string(index=False))
    best = df.loc[df.best_mlog10p.idxmax()] if len(df) else None
    hits = q(HITS_SQL, {"gene": gene}, release=release, force=True, quiet=True)
    print(f"pLoF burden hits at P < 1e-5: {len(hits)}")
    if len(hits):
        print(hits.to_string(index=False))
    return {"release": release, "n_plof_tests": int(df.n_tests.sum()),
            "best_mlog10p": float(best.best_mlog10p) if best is not None else None,
            "best_trait": best.best_trait if best is not None else None,
            "best_source": best.source if best is not None else None,
            "n_tests_p_lt_1e5": int(df.n_p_lt_1e5.sum()) if len(df) else 0,
            "hits_p_lt_1e5": json.loads(hits.to_json(orient="records")),
            "by_source": json.loads(df.to_json(orient="records"))}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gene", required=True)
    ap.add_argument("--mgi-id", default=None, help="e.g. MGI:109147 (Oxtr)")
    ap.add_argument("--release", required=True, help="DAL release (use the safety profile's)")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    print(f"Run at {datetime.now()} | {vars(args)}")
    ev = {"gene": args.gene, "fetched": datetime.now().isoformat(timespec="seconds"),
          "gnomad": gnomad(args.gene), "omim": omim(args.gene), "mgi": mgi(args.mgi_id),
          "vsas": vsas(args.gene, args.release)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(ev, indent=2, default=str))
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
