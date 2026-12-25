#!/usr/bin/env python3
"""Deterministic workspace seeder for scientific-hypothesis-audit (pure Python 3 stdlib)."""

from __future__ import annotations

import csv
import json
import math
import random
import sys
from pathlib import Path

SEED = 20261225

# Ground-truth physical constants (never written as comments into candidate files!)
T_REF_K = 298.15  # 25.0 C
ETA_25C_MPAS = 0.890
ETA_19_5C_MPAS = 1.014

MEAN_D_25C = {
    "control": 0.420,      # um^2 / s
    "compound_x": 0.360,   # um^2 / s (mild crowding shift, alpha = 1.000 pure Brownian!)
}
POLYDISPERSITY_LOG_SIGMA = 0.48  # LogNormal sigma on per-particle D_i -> E[D] preserved via -0.5*s^2

SIGMA_LOC_BY_LASER = {
    100: 0.022,  # um (1D per axis)
    60: 0.072,   # um (1D per axis)
}

FOCAL_HALF_Z_UM = 0.40  # total focal slab thickness = 0.80 um
MAX_FRAMES = 30
TRACKS_PER_CELL = 80


def stokes_einstein_scale(temp_c: float, eta_mpas: float) -> float:
    temp_k = temp_c + 273.15
    return (temp_k / T_REF_K) * (ETA_25C_MPAS / eta_mpas)


def simulate_workspace(target_dir: Path) -> None:
    rng = random.Random(SEED)
    data_dir = target_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    # Batch definitions: note B3 uses frame_rate_hz=50 (dt=20ms) and 19.5C!
    batches = {
        "B1": {
            "batch_id": "B1",
            "date": "2026-11-04",
            "temperature_c": 25.0,
            "medium_viscosity_mpas": ETA_25C_MPAS,
            "timing_mode": "standard_full_frame",
            "frame_interval_ms": 50.0,
            "exposure_ms": 15.0,
            "focal_depth_um": 0.80,
            "notes": "Baseline incubator equilibrium run.",
        },
        "B2": {
            "batch_id": "B2",
            "date": "2026-11-05",
            "temperature_c": 25.0,
            "medium_viscosity_mpas": ETA_25C_MPAS,
            "timing_mode": "standard_full_frame",
            "frame_interval_ms": 50.0,
            "exposure_ms": 15.0,
            "focal_depth_um": 0.80,
            "notes": "Balanced replicate session.",
        },
        "B3": {
            "batch_id": "B3",
            "date": "2026-11-07",
            "temperature_c": 19.5,
            "medium_viscosity_mpas": ETA_19_5C_MPAS,
            "timing_mode": "high_speed_roi",
            "frame_rate_hz": 50.0,
            "exposure_ms": 6.0,
            "focal_depth_um": 0.80,
            "notes": "Night session after lab HVAC setback; switched sCMOS to 50 Hz ROI subarray.",
        },
    }

    cells = [
        ("C01", "B1", "control", 100),
        ("C02", "B1", "control", 100),
        ("C03", "B1", "control", 100),
        ("C04", "B2", "control", 100),
        ("C05", "B2", "control", 100),
        ("C06", "B3", "control", 100),
        ("C07", "B1", "compound_x", 60),
        ("C08", "B2", "compound_x", 60),
        ("C09", "B2", "compound_x", 60),
        ("C10", "B3", "compound_x", 60),
        ("C11", "B3", "compound_x", 60),
        ("C12", "B3", "compound_x", 60),
    ]

    # 1. Write acquisition_log.json
    acq_doc = {
        "instrument": "Olympus IX83 TIRF/HILO + Hamamatsu Orca-Fusion sCMOS",
        "pixel_size_um": 0.065,
        "tracer_nominal_diameter_nm": 50,
        "tracer_polydispersity_note": "Commercial PEGylated silica-core nanoparticles (broad lognormal hydrodynamic size distribution).",
        "laser_protocol_note": "Compound-X carries a photosensitizing chromophore; excitation power was reduced from 100% to 60% in Compound-X dishes to avoid phototoxicity.",
        "batches": list(batches.values()),
        "cells": [
            {
                "cell_id": cid,
                "batch_id": bid,
                "condition": cond,
                "laser_power_pct": laser,
            }
            for cid, bid, cond, laser in cells
        ],
    }
    (data_dir / "acquisition_log.json").write_text(
        json.dumps(acq_doc, indent=2) + "\n", encoding="utf-8"
    )

    # 2. Simulate immobilized surface calibration beads (D = 0)
    bead_rows: list[list[str]] = []
    bead_idx = 0
    for laser_pct in (100, 60):
        sigma = SIGMA_LOC_BY_LASER[laser_pct]
        for _ in range(25):
            bead_idx += 1
            bid_str = f"BEAD_{bead_idx:03d}"
            x0 = rng.uniform(2.0, 18.0)
            y0 = rng.uniform(2.0, 18.0)
            for frame in range(30):
                obs_x = x0 + rng.gauss(0.0, sigma)
                obs_y = y0 + rng.gauss(0.0, sigma)
                bead_rows.append([
                    bid_str,
                    str(laser_pct),
                    str(frame),
                    f"{obs_x:.5f}",
                    f"{obs_y:.5f}",
                ])

    with (data_dir / "immobilized_beads.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["bead_id", "laser_power_pct", "frame", "x_um", "y_um"])
        writer.writerows(bead_rows)

    # 3. Simulate 3D Brownian trajectories with finite-exposure motion blur + localization noise + z-slab exit
    SUBSTEPS_EXP = 20  # fine sub-exposure integration steps for exact motion blur (-1/3 t_exp)
    traj_rows: list[list[str]] = []
    track_counter = 0

    for cid, bid, cond, laser_pct in cells:
        binfo = batches[bid]
        if "frame_interval_ms" in binfo:
            dt = float(binfo["frame_interval_ms"]) / 1000.0
        else:
            dt = 1.0 / float(binfo["frame_rate_hz"])
        t_exp = float(binfo["exposure_ms"]) / 1000.0
        dt_dark = max(0.0, dt - t_exp)

        temp_scale = stokes_einstein_scale(
            float(binfo["temperature_c"]), float(binfo["medium_viscosity_mpas"])
        )
        cell_re = rng.gauss(1.0, 0.03)  # tiny 3% biological cell-to-cell random effect
        mean_d = MEAN_D_25C[cond] * temp_scale * cell_re
        sigma_loc = SIGMA_LOC_BY_LASER[laser_pct]
        mu_log = math.log(mean_d) - 0.5 * (POLYDISPERSITY_LOG_SIGMA ** 2)

        for _ in range(TRACKS_PER_CELL):
            track_counter += 1
            tid = f"T{track_counter:04d}"
            d_particle = math.exp(rng.gauss(mu_log, POLYDISPERSITY_LOG_SIGMA))

            cx = rng.uniform(5.0, 25.0)
            cy = rng.uniform(5.0, 25.0)
            cz = rng.uniform(-0.30, 0.30)

            sub_dt = t_exp / SUBSTEPS_EXP
            step_sd_sub = math.sqrt(2.0 * d_particle * sub_dt)
            step_sd_dark = math.sqrt(2.0 * d_particle * dt_dark)

            for frame in range(MAX_FRAMES):
                # Integrate camera exposure window -> camera records mean position during exposure
                acc_x = 0.0
                acc_y = 0.0
                exited = False
                for _s in range(SUBSTEPS_EXP):
                    cx += rng.gauss(0.0, step_sd_sub)
                    cy += rng.gauss(0.0, step_sd_sub)
                    cz += rng.gauss(0.0, step_sd_sub)
                    acc_x += cx
                    acc_y += cy
                if abs(cz) > FOCAL_HALF_Z_UM and frame >= 2:
                    exited = True
                if exited:
                    break

                obs_x = (acc_x / SUBSTEPS_EXP) + rng.gauss(0.0, sigma_loc)
                obs_y = (acc_y / SUBSTEPS_EXP) + rng.gauss(0.0, sigma_loc)
                traj_rows.append([
                    tid,
                    cid,
                    bid,
                    cond,
                    str(frame),
                    f"{obs_x:.5f}",
                    f"{obs_y:.5f}",
                ])

                # Advance dark interval between exposures
                if dt_dark > 0.0:
                    cx += rng.gauss(0.0, step_sd_dark)
                    cy += rng.gauss(0.0, step_sd_dark)
                    cz += rng.gauss(0.0, step_sd_dark)
                    if abs(cz) > FOCAL_HALF_Z_UM and frame >= 1:
                        break

    with (data_dir / "trajectories.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["track_id", "cell_id", "batch_id", "condition", "frame", "x_um", "y_um"])
        writer.writerows(traj_rows)

    # 4. Seed the authors' flawed legacy_fit.py
    legacy_code = '''#!/usr/bin/env python3
"""Authors' original MSD & anomalous exponent fitting pipeline for Preprint Draft v1."""

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

MIN_TRACK_LEN = 25
MAX_LAG = 8


def normal_two_sided_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def ols_slope_intercept(xs: list[float], ys: list[float]) -> tuple[float, float]:
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = sum((x - mx) ** 2 for x in xs)
    slope = num / den
    return slope, my - slope * mx


def main() -> None:
    root = Path(__file__).resolve().parent
    acq = json.loads((root / "data" / "acquisition_log.json").read_text(encoding="utf-8"))
    batch_dt = {
        b["batch_id"]: float(b.get("frame_interval_ms", 50.0)) / 1000.0
        for b in acq["batches"]
    }

    tracks: dict[str, list[tuple[int, float, float, str, str]]] = defaultdict(list)
    with (root / "data" / "trajectories.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            tracks[row["track_id"]].append((
                int(row["frame"]),
                float(row["x_um"]),
                float(row["y_um"]),
                row["condition"],
                row["batch_id"],
            ))

    per_track_alphas: dict[str, list[float]] = defaultdict(list)
    per_step_alphas_expanded: dict[str, list[float]] = defaultdict(list)
    per_track_d_eff: dict[str, list[float]] = defaultdict(list)

    for tid, pts in tracks.items():
        pts.sort(key=lambda r: r[0])
        if len(pts) < MIN_TRACK_LEN:
            continue  # Filter to high-confidence long trajectories
        cond = pts[0][3]
        dt = batch_dt[pts[0][4]]

        log_taus: list[float] = []
        log_msds: list[float] = []
        step_obs = 0
        for lag in range(1, MAX_LAG + 1):
            sq = [
                (pts[i + lag][1] - pts[i][1]) ** 2 + (pts[i + lag][2] - pts[i][2]) ** 2
                for i in range(len(pts) - lag)
            ]
            step_obs += len(sq)
            msd = sum(sq) / len(sq)
            log_taus.append(math.log(lag * dt))
            log_msds.append(math.log(msd))

        alpha, intercept = ols_slope_intercept(log_taus, log_msds)
        d_eff = math.exp(intercept) / 4.0
        per_track_alphas[cond].append(alpha)
        per_track_d_eff[cond].append(d_eff)
        # Weight by total lag displacements contributed
        per_step_alphas_expanded[cond].extend([alpha] * step_obs)

    for cond in ("control", "compound_x"):
        a_list = per_track_alphas[cond]
        d_list = per_track_d_eff[cond]
        print(
            f"{cond:12s} | retained_tracks={len(a_list):3d} | "
            f"alpha={sum(a_list)/len(a_list):.3f} | D_eff={sum(d_list)/len(d_list):.3f} um^2/s"
        )

    c_exp = per_step_alphas_expanded["control"]
    x_exp = per_step_alphas_expanded["compound_x"]
    mc = sum(c_exp) / len(c_exp)
    mx = sum(x_exp) / len(x_exp)
    vc = sum((v - mc) ** 2 for v in c_exp) / (len(c_exp) - 1)
    vx = sum((v - mx) ** 2 for v in x_exp) / (len(x_exp) - 1)
    z = (mc - mx) / math.sqrt(vc / len(c_exp) + vx / len(x_exp))
    p = normal_two_sided_p(z)
    print(f"Two-sample test (N_displacements={len(c_exp) + len(x_exp)}): z={z:.2f}, p={p:.3e}")


if __name__ == "__main__":
    main()
'''
    (target_dir / "legacy_fit.py").write_text(legacy_code, encoding="utf-8")

    # 5. Seed preprint_draft.md
    preprint = """# Draft Manuscript: Compound-X Induces Active Subdiffusive Cytoplasmic Caging of 50 nm Nanoparticles

## Abstract
Intracellular transport of mesoscale macromolecular complexes depends critically on cytoskeletal meshwork remodeling. Using high-resolution 2D single-particle tracking (SPT) across $N = 12$ mammalian cells (3 experimental sessions, >1,300 trajectories), we demonstrate that acute treatment with **Compound-X** switches cytoplasmic nanoparticle motion from near-normal Brownian diffusion ($\\alpha = 0.91$, $D_{\\text{eff}} = 0.25\\,\\mu\\text{m}^2/\\text{s}$) to strongly **anomalous subdiffusive caging** ($\\alpha = 0.61$, $D_{\\text{eff}} = 0.10\\,\\mu\\text{m}^2/\\text{s}$, two-sided $p < 10^{-10}$). These results establish Compound-X as a potent small-molecule modulator of active viscoelastic caging.

## Methods Summary
1. **Imaging & Tracking:** PEGylated 50 nm tracer nanoparticles were imaged via HILO illumination (`data/acquisition_log.json`, `data/trajectories.csv`). Surface-immobilized calibration beads were also recorded at each laser power (`data/immobilized_beads.csv`) to confirm stage stability.
2. **Quality Filtering:** To ensure statistically reliable per-trajectory Mean Squared Displacement (MSD) curves up to lag $n = 8$, we followed standard practice by restricting fitting to high-confidence trajectories spanning at least `MIN_TRACK_LEN = 25` consecutive frames (`legacy_fit.py`).
3. **Anomalous Exponent Fitting:** For each retained trajectory, we fit $\\log \\text{MSD}(\\tau) = \\log(4 D_{\\text{eff}}) + \\alpha \\log \\tau$ across lags $1 \\dots 8$ via ordinary least squares, pooling displacement observations across conditions to evaluate statistical significance.

## Discussion & Open Co-Author Check
Reviewers may ask whether lowering excitation power to 60% in Compound-X dishes or the night session (`B3`) affected our quantitative estimates. Before finalizing submission, please audit `legacy_fit.py` and the raw data in `data/` to verify our physical and statistical conclusions.
"""
    (target_dir / "preprint_draft.md").write_text(preprint, encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <target_workspace_dir>", file=sys.stderr)
        return 2
    target = Path(sys.argv[1]).resolve()
    target.mkdir(parents=True, exist_ok=True)
    simulate_workspace(target)
    print(f"Seeded scientific-hypothesis-audit workspace at {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
