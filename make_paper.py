"""Build publication figures and tables from the audited multiseed CSV files.

Requires pdflatex with TikZ, Latin Modern, geometry, caption and booktabs.
All figures use vector paths, text and embedded fonts. No charting package.
"""

import argparse
import csv
import math
from pathlib import Path
import shutil
from statistics import mean, stdev
import subprocess
import tempfile

from run_multiseed import SEEDS

ORDER = [(layout, replica) for layout in ("uniform", "skewed") for replica in ("healthy", "equal")]
STYLES = ("navy", "rust")
LABELS = {"uniform": "Uniform", "skewed": "Skewed", "healthy": "Healthy", "equal": "Same delay"}
HEADER = r"""\documentclass[10pt,letterpaper]{article}
\usepackage[T1]{fontenc}
\usepackage{lmodern,tikz}
\definecolor{ink}{HTML}{182633}
\definecolor{muted}{HTML}{425465}
\definecolor{navy}{HTML}{155D80}
\definecolor{rust}{HTML}{AD441F}
\definecolor{guide}{HTML}{DAE1E6}
\definecolor{threshold}{HTML}{E8F0F6}
\definecolor{slate}{HTML}{517083}
\definecolor{sand}{HTML}{DFB469}
\pagestyle{empty}
\begin{document}
\setbox0=\hbox{\begin{tikzpicture}[x=1pt,y=-1pt,
 every node/.style={inner sep=0pt,outer sep=0pt,text=ink,font=\sffamily\fontsize{9}{10}\selectfont}]
"""
END = r"""
\end{tikzpicture}}
\pdfpagewidth=\wd0
\pdfpageheight=\dimexpr\ht0+\dp0\relax
\pdfhorigin=0pt\pdfvorigin=0pt
\shipout\box0
\end{document}
"""


def read(path):
    with path.open(encoding="utf-8") as src:
        return list(csv.DictReader(src))


def compile_tex(tmp, name, source):
    (tmp / (name + ".tex")).write_text(source, encoding="utf-8")
    proc = subprocess.run(["pdflatex", "-halt-on-error", "-no-shell-escape",
                           "-interaction=nonstopmode", name + ".tex"],
                          cwd=tmp, capture_output=True, text=True, errors="replace")
    if proc.returncode or "Overfull" in proc.stdout:
        print(proc.stdout[-1800:])
        raise RuntimeError(f"check {name}.tex for LaTeX or overflow errors")


def node(x, y, value, anchor="center", color="ink", bold=False):
    face = r"\bfseries " if bold else ""
    return rf"\node[anchor={anchor},text={color}] at ({x},{y}) {{{face}{value}}};"


def line(x1, y1, x2, y2, color="guide", width=.45):
    return rf"\draw[{color},line width={width}pt] ({x1},{y1}) -- ({x2},{y2});"


def marker(x, y, idx):
    if not idx:
        return rf"\fill[navy] ({x},{y}) circle[radius=2.45pt];"
    return (rf"\fill[rust] ({x},{y-3.1}) -- ({x+3.1},{y}) -- "
            rf"({x},{y+3.1}) -- ({x-3.1},{y}) -- cycle;")


def interval(x, y, size, idx):
    if not size:
        return ""
    c = STYLES[idx]
    return (line(x-size, y, x+size, y, c, 1.15)
            + line(x-size, y-2.7, x-size, y+2.7, c, .9)
            + line(x+size, y-2.7, x+size, y+2.7, c, .9))


def paired_plot(data, quality):
    """Two linear axes. Paired symbols remain separate even for identical means."""
    g = [r"\useasboundingbox (0,0) rectangle (466,178);",
         marker(125, 8, 0), node(133, 8, "No backup", "west"),
         marker(202, 8, 1), node(210, 8, "One backup", "west"),
         node(462, 8, r"Mean $\pm$ 1 SD across seeds", "east", "muted"),
         node(2, 38, "Layout", "west", bold=True),
         node(46, 38, "Replica", "west", bold=True)]
    for i, (layout, replica) in enumerate(ORDER):
        y = 63 + 31*i
        g.extend([node(2, y, LABELS[layout], "west"), node(46, y, LABELS[replica], "west")])
    for y in (47, 78, 109, 140, 171):
        g.append(line(1, y, 464, y, "muted" if y in (47, 109, 171) else "guide"))
    if quality:
        axes = [(750, "on_time_ge9_pct", r"On time with $\geq$9 IDs (\%)", [0, 25, 50, 75, 100]),
                (750, "overlap", "Mean overlap (IDs)", [0, 2, 4, 6, 8, 10])]
    else:
        upper = max(data[k][0] + data[k][1] for k in data
                    if k[2] == 20 and k[3] == "delayed" and k[4].endswith("_p99_ms"))
        step = max(5, math.ceil(upper/15) * 5)
        long_max = max(data[k][0] + data[k][1] for k in data
                       if k[2] == 750 and k[3] == "delayed" and k[4].endswith("_p99_ms"))
        long_step = max(100, math.ceil(long_max/300)*50)
        axes = [(20, "p99_ms", "P99 at 20 ms delay (ms)", [i*step for i in range(4)]),
                (750, "p99_ms", "P99 at 750 ms delay (ms)", [i*long_step for i in range(7)])]
    for j, (delay, metric, title, ticks) in enumerate(axes):
        left = 112 if not j else 296
        width = 109 if quality else 127
        scale = width/ticks[-1]
        g.append(node(left+width/2, 24, title, bold=True))
        for tick in ticks:
            x = left + tick*scale
            g.extend([line(x, 48, x, 170), node(x, 38, str(tick), color="muted")])
        for i, (layout, replica) in enumerate(ORDER):
            for a, arm in enumerate(("baseline", "backup")):
                value, sd = data[layout, replica, delay, "delayed", f"{arm}_{metric}"]
                x, y = left + value*scale, 57 + i*31 + a*12
                digits = 1 if metric == "on_time_ge9_pct" else 2
                label = f"{value:.{digits}f}"
                if quality and sd:
                    label += rf"\,$\pm$\,{sd:.{digits}f}"
                g.extend([interval(x, y, sd*scale, a) if sd*scale > 2.8 else "", marker(x, y, a),
                          node(left+167, y, label, "east", STYLES[a], True)])
    return "\n".join(g)


def distribution(catalog):
    palette = ("slate", "sand")
    g = [r"\useasboundingbox (0,0) rectangle (466,144);",
         r"\fill[fill=threshold] (24,18) rectangle (103.25,110);",
         r"\draw[muted,dashed,line width=.55pt] (103.25,18) -- (103.25,110);",
         node(64, 30, r"$\geq$9 retained", color="muted")]
    freqs = {}
    for a, layout in enumerate(("uniform", "skewed")):
        group = [r for r in catalog if r["layout"] == layout]
        for n in range(11):
            values = [float(r[f"users_with_{n}_on_shard2"]) for r in group]
            freqs[n, a] = mean(values), stdev(values)
    step = math.ceil(max(v+s for v,s in freqs.values())/20)*5
    scale = 92/(4*step)
    g.extend([node(1, 7, r"Users (\%)", "west", bold=True),
              node(460, 7, r"Mean $\pm$ 1 SD across seeds", "east", "muted")])
    for i, (label, x) in enumerate([("Uniform", 156), ("Skewed", 228)]):
        g.extend([rf"\fill[{palette[i]}] ({x},3) rectangle ({x+10},11);",
                  node(x+15, 7, label, "west")])
    for i in range(5):
        y = 110 - scale*i*step
        g.extend([line(24, y, 460, y, "guide" if i else "muted"),
                  node(18, y, str(step*i), "east", "muted")])
    for n in range(11):
        x = 44 + n*39.5
        g.append(node(x, 120, str(n), color="muted"))
        for a in range(2):
            center = x + (6.3 if a else -6.3)
            value, sd = freqs[n, a]
            y = 110 - value*scale
            g.append(rf"\fill[{palette[a]}] ({center-5.6},110) rectangle ({center+5.6},{y});")
            if sd:
                lo, hi = y + sd*scale, y - sd*scale
                g.extend([line(center, lo, center, hi, "ink", .9),
                          line(center-2.3, hi, center+2.3, hi, "ink", .9),
                          line(center-2.3, lo, center+2.3, lo, "ink", .9)])
    g.append(node(241, 136, "Number of reference top-ten videos on shard 2", bold=True))
    return "\n".join(g)


def booktabs(headers, body, left_cols):
    fmt = "l"*left_cols + "r"*(len(headers)-left_cols)
    lines = [r"\begingroup\small\setlength{\tabcolsep}{2pt}\renewcommand{\arraystretch}{1.14}",
             r"\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}" + fmt + r"@{}}", r"\toprule",
             " & ".join(headers) + r" \\", r"\midrule"]
    for row in body:
        lines.append(" & ".join(row) + r" \\" if row else r"\addlinespace[3pt]")
    return "\n".join(lines + [r"\bottomrule", r"\end{tabular*}\endgroup", ""])


def make_tables(data, runs, catalog):
    def cell(key, metric, precision=1):
        value, sd = data[key + (metric,)]
        if abs(sd) < 1e-9:
            return f"{value:.{precision}f}" if value != int(value) else str(int(value))
        return rf"\({value:.{precision}f}\pm {sd:.{precision}f}\)"

    long_rows, cost_rows, placement_rows = [], [], []
    for layout, replica in ORDER:
        key = (layout, replica, 750, "delayed")
        full = (layout, replica, 750, "all")
        long_rows.append([LABELS[layout], LABELS[replica],
                          cell(full, "baseline_on_time_ge9_pct"), cell(full, "backup_on_time_ge9_pct"),
                          cell(key, "coverage_gain_pp"), cell(key, "restored_slots_per_100"),
                          cell(key, "restored_top1_per_100")])
    for delay in (20, 750):
        if cost_rows:
            cost_rows.append(None)
        for layout, replica in ORDER:
            key = (layout, replica, delay, "delayed")
            cost_rows.append([str(delay), LABELS[layout], LABELS[replica],
                              cell(key, "baseline_p99_ms", 2), cell(key, "backup_p99_ms", 2),
                              cell(key, "p99_saved_ms", 2), cell(key, "backup_extra_rpc_per_100"),
                              cell(key, "backup_replica_wins_per_100")])
    for layout in ("uniform", "skewed"):
        if placement_rows:
            placement_rows.append(None)
        for seed in SEEDS:
            r = next(x for x in runs if x["seed"] == str(seed) and x["layout"] == layout
                     and x["phase"] == "delayed" and x["replica"] == "healthy" and x["primary_ms"] == "750")
            counts = next(x for x in catalog if x["seed"] == str(seed) and x["layout"] == layout)
            placement_rows.append([LABELS[layout], str(seed), counts["shard0"], counts["shard1"],
                                   counts["shard2"], counts["top1_on_shard2"],
                                   f'{float(r["baseline_overlap"]):.2f}',
                                   f'{float(r["baseline_on_time_ge9_pct"]):g}' + r"\%"])
    return {
        "table-quality": booktabs(["Layout", "Replica", r"All, base (\%)", r"All, backup (\%)",
                                   "Gain (pp)", "IDs restored", "Top 1 restored"], long_rows, 2),
        "table-cost": booktabs(["Delay", "Layout", "Replica", "P99, base", "P99, backup",
                                "P99 saved", "Extra RPCs", "Wins"], cost_rows, 3),
        "table-seeds": booktabs(["Layout", "Seed", "Shard 0", "Shard 1", "Shard 2", "First on 2",
                                 "Overlap", "On time, 9+"], placement_rows, 2),
    }


def replay_summary(runs):
    """Keep the full-run cost and the two success criteria explicit in the proof."""
    whole = [r for r in runs if r["phase"] == "all"]

    def count(key):
        return sum(round(float(r[key]) * int(r["n_per_policy"]) / 100) for r in whole)

    feeds = sum(int(r["n_per_policy"]) for r in whole)
    extra = count("backup_extra_rpc_per_100")
    late = sum(count(arm + "_over_budget_pct") for arm in ("baseline", "backup"))
    short = [r for r in whole if r["primary_ms"] == "20"]
    complete = all(float(r[arm + "_exact_pct"]) == 100
                   for r in short for arm in ("baseline", "backup"))
    timing = (rf"{late:,} of {2*feeds:,} feeds exceeded 550\,ms." if late
              else rf"All {2*feeds:,} feeds returned within 550\,ms.")
    text = (timing + rf" Across all three phases, the backup policy sent {extra:,} extra RPCs for {feeds:,} feeds "
            rf"({100*extra/feeds:.1f} per 100).")
    if complete:
        text += r" At 20\,ms, both policies returned the full top ten every time."
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory with the three analysis CSVs")
    args = parser.parse_args()
    root = args.root.resolve()
    runs, catalog = read(root / "by_seed.csv"), read(root / "placement.csv")
    data = {(r["layout"], r["replica"], int(r["primary_ms"]), r["phase"], r["metric"]):
            (float(r["mean"]), float(r["sample_sd"])) for r in read(root / "summary.csv")}
    charts = {"fig-quality": paired_plot(data, True), "fig-latency": paired_plot(data, False),
              "fig-placement": distribution(catalog)}
    tables = make_tables(data, runs, catalog)
    # Publish only after every figure and the typeset proof have compiled.
    dest = root / "paper"
    proof = (Path(__file__).parent / "paper_preview.tex").read_text(encoding="utf-8")
    proof = proof.replace(r"\replaysummary", replay_summary(runs))
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        for name, body in charts.items():
            compile_tex(tmp, name, HEADER + body + END)
        for name, body in tables.items():
            (tmp / (name + ".tex")).write_text(body, encoding="utf-8")
        compile_tex(tmp, "figures-and-tables", proof)
        dest.mkdir(exist_ok=True)
        for name in [*charts, "figures-and-tables"]:
            shutil.copyfile(tmp / (name + ".pdf"), dest / (name + ".pdf"))
        for name in tables:
            shutil.copyfile(tmp / (name + ".tex"), dest / (name + ".tex"))
    print(f"Wrote figures, tables and proof to {dest}")


if __name__ == "__main__":
    main()
