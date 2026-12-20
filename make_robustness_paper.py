"""Build two vector plots, three booktabs tables and a standalone two-page proof."""

import argparse
from pathlib import Path
import shutil
import tempfile

from analyze_robustness import LAYOUTS, THRESHOLDS
from make_paper import (END, HEADER, LABELS, STYLES, booktabs, compile_tex, interval,
                        line, marker, node, read)
from run_multiseed import SEEDS

COHORT = {"original": "1--100", "heldout": "101--200"}
# Suppress time and path metadata so repeat builds with the same TeX are identical.
PDF_SETTINGS = r"\pdfinfoomitdate=1\pdftrailerid{}\pdfsuppressptexinfo=15" + "\n"


def legend():
    return [marker(6, 8, 0), node(14, 8, "Uniform", "west"),
            marker(72, 8, 1), node(80, 8, "Skewed", "west")]


def spread(value, sd, digits=2):
    return rf"\({float(value):.{digits}f}\,\pm\,{float(sd):.{digits}f}\)"


def gain_chart(rates, gaps):
    """Plot the change in on-time coverage during the delayed phase."""
    g = [r"\useasboundingbox (0,0) rectangle (466,166);", *legend(),
         node(464, 8, r"750 ms fault, healthy replica \quad Mean $\pm$ 1 SD", "east", "muted"),
         node(2, 31, "Required", "west", bold=True),
         node(192, 26, "Gain in pass rate (percentage points)", bold=True),
         node(351, 31, "Gain", bold=True), node(430, 31, "Gap", bold=True),
         r"\fill[threshold] (0,85) rectangle (466,123);"]
    for y in (47, 85, 123, 161):
        g.append(line(0, y, 466, y, "muted" if y in (47, 161) else "guide"))
    for tick in range(60, 101, 10):
        x = 82 + (tick - 60) * 5.5
        g.extend([line(x, 47, x, 161), node(x, 39, str(tick), color="muted")])
    for i, t in enumerate(THRESHOLDS):
        y = 66 + i * 38
        g.append(node(2, y, rf"$\geq {t}$/10" if t < 10 else "10/10", "west", bold=t == 9))
        if t == 9:
            g.append(node(40, y, "primary", "west", "navy"))
        for j, layout in enumerate(LAYOUTS):
            row = rates[layout, "delayed", t]
            mu, sd = float(row["gain_pp_mean"]), float(row["gain_pp_sd"])
            x, ypos = 82 + (mu - 60) * 5.5, y + (7 if j else -7)
            if not 60 <= mu <= 100:
                raise ValueError("gain outside plotted range for the recorded experiment")
            g.extend([interval(x, ypos, sd * 5.5, j), marker(x, ypos, j),
                      node(380, ypos, spread(mu, sd), "east", STYLES[j])])
        g.append(node(464, y, spread(gaps[t]["mean"], gaps[t]["sample_sd"]), "east", bold=True))
    return "\n".join(g)


def placement_chart(samples):
    """Show each paired observation on the same axis, including the small gaps."""
    g = [r"\useasboundingbox (0,0) rectangle (466,206);", *legend(),
         node(464, 8, "Frozen placement, offline rankings", "east", "muted"),
         node(2, 35, "Users", "west", bold=True), node(76, 35, "Seed", "east", bold=True),
         node(202, 26, "Mean top-ten IDs on shard 2 per feed", bold=True),
         node(351, 35, "Uniform", bold=True), node(400, 35, "Skewed", bold=True),
         node(450, 35, "Gap", bold=True)]
    for tick in range(2, 9):
        x = 97 + 35 * (tick - 2)
        g.extend([line(x, 49, x, 199), node(x, 40, str(tick), color="muted")])
    for y in (49, 124, 199):
        g.append(line(0, y, 466, y, "muted"))
    for i, cohort in enumerate(COHORT):
        g.append(node(2, 86.5 + 75*i, COHORT[cohort], "west", bold=True))
        for j, seed in enumerate(SEEDS):
            y = 61.5 + 75*i + 25*j
            g.append(node(76, y, str(seed), "east"))
            u, s = [float(samples[cohort, layout, seed]["positions_per_feed"]) for layout in LAYOUTS]
            if min(u, s) < 2 or max(u, s) > 8:
                raise ValueError("placement outside plotted range for the recorded experiment")
            left, right = 97 + 35*(u-2), 97 + 35*(s-2)
            g.extend([line(left, y-3, right, y+3, "muted", .65),
                      marker(left, y-3, 0), marker(right, y+3, 1),
                      node(351, y, f"{u:.2f}", color="navy", bold=True),
                      node(400, y, f"{s:.2f}", color="rust", bold=True),
                      node(464, y, rf"\({s-u:+.2f}\)", "east")])
    return "\n".join(g)


def fraction(row, key):
    return f"{row[key]}/{row['n']}"


def tables(rates, cohorts):
    sensitivity, recovery, missing = [], [], []
    for layout in LAYOUTS:
        if sensitivity:
            sensitivity.append(None)
        for t in THRESHOLDS:
            fault, full = (rates[layout, phase, t] for phase in ("delayed", "all"))
            sensitivity.append([LABELS[layout], str(t), fraction(fault, "baseline_pass"),
                                fraction(fault, "backup_pass"), fraction(full, "baseline_pass"),
                                fraction(full, "backup_pass"),
                                spread(full["gain_pp_mean"], full["gain_pp_sd"])])
    for label, metric in [("Extra candidate RPCs", "extra_rpc"), ("New passes at 9/10", "new_pass"),
                          ("Top-ten IDs restored", "restored_ids"),
                          ("Top-ranked IDs restored", "restored_first")]:
        u, s = (int(rates[layout, "delayed", 9][metric]) for layout in LAYOUTS)
        ratio = rf"\({s/u:.2f}\times\)" if u else "---"
        recovery.append([label, f"{u:,}", f"{s:,}", ratio])
    for cohort in COHORT:
        if missing:
            missing.append(None)
        for layout in LAYOUTS:
            row = cohorts[cohort, layout]
            missing.append([COHORT[cohort], LABELS[layout],
                            spread(row["overlap_mean"], row["overlap_sd"]),
                            fraction(row, "first_choices"),
                            *[fraction(row, f"retain_{t}") for t in THRESHOLDS]])
    return {
        "table-thresholds": booktabs(
            ["Layout", "IDs", "Fault, base", "Fault, backup", "All, base", "All, backup",
             "All, gain (pp)"], sensitivity, 1),
        "table-recovery": booktabs(["Outcome", "Uniform", "Skewed", "Skewed / uniform"], recovery, 1),
        "table-heldout": booktabs(
            ["Users", "Layout", "Overlap", "Top 1 lost", r"$\geq 8$", r"$\geq 9$", "10/10"], missing, 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path("results/robustness"))
    root = parser.parse_args().root
    rows = read(root / "thresholds.csv")
    rates = {(r["layout"], r["phase"], int(r["threshold"])): r for r in rows
             if r["replica"] == "healthy" and r["primary_ms"] == "750"}
    gaps = {int(r["threshold"]): r for r in read(root / "threshold_gaps.csv")
            if r["replica"] == "healthy" and r["primary_ms"] == "750" and r["phase"] == "delayed"}
    cohorts = {(r["cohort"], r["layout"]): r for r in read(root / "cohorts.csv")}
    diffs = {r["cohort"]: r for r in read(root / "cohort_gaps.csv")
             if r["metric"] == "positions_per_feed"}
    samples = {(r["cohort"], r["layout"], int(r["seed"])): r
               for r in read(root / "cohorts_by_seed.csv")}
    figures = {"fig-thresholds": gain_chart(rates, gaps), "fig-heldout": placement_chart(samples)}
    fragments = tables(rates, cohorts)
    # The proof interprets this specific recording. Refuse to silently reuse its
    # narrative for other runs with different control outcomes.
    if any((r["primary_ms"] == "20" and r["baseline_pass"] != r["n"]) or
           (r["replica"] == "equal" and (int(r["new_pass"]) or int(r["lost_pass"]))) or
           (r["replica"] == "healthy" and r["backup_pass"] != r["n"]) or
           (r["phase"] == "delayed" and r["extra_rpc"] != r["n"])
           for r in rows):
        raise ValueError("control outcomes changed, review the proof text")
    proof = Path(__file__).with_name("robustness_preview.tex").read_text(encoding="utf-8")
    for cohort, gap in diffs.items():
        proof = proof.replace("@" + cohort + "@", spread(gap["mean"], gap["sample_sd"]))
    dest = root / "paper"
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        for name, body in figures.items():
            compile_tex(tmp, name, PDF_SETTINGS + HEADER + body + END)
        for name, body in fragments.items():
            (tmp / (name + ".tex")).write_text(body, encoding="utf-8")
        compile_tex(tmp, "figures-and-tables", PDF_SETTINGS + proof)
        dest.mkdir(exist_ok=True)
        for item in [*figures, "figures-and-tables", *fragments]:
            filename = item + (".tex" if item in fragments else ".pdf")
            shutil.copyfile(tmp / filename, dest / filename)
    print(f"Wrote vector figures, LaTeX tables and a standalone preview to {dest}")


if __name__ == "__main__":
    main()
