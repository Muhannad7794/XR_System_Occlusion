"""
validation_common.py
====================
Shared definitions for the system validation service.

What the service measures
-------------------------
A recording of the final composite shows two objects side by side:
    - a real ChArUco board on a stand (part of the camera image), and
    - a virtual ArUco marker placed in the same plane (part of the CG layer).
The board gives the true camera motion in every frame. From it, the position
where the virtual marker should appear is computed. The difference between the
marker and that position is the error of the complete system.

Both objects are measured in the same frame, so shaking or uneven panning
moves them together and does not create an error by itself. An error appears
only when the CG layer does not follow the camera correctly.

Board definition and detector come from spatial_alignment/calib_common.py, so
validation and calibration always use the same board.

Folder layout (inside data/)
----------------------------
    raw/validation/<run>.mp4            recording (input, .mp4 or .mkv)
    json_output/validation/<run>/       settings, per-frame data and results
    plots/validation/<run>/             plots of one run
    json_output/validation/runs.csv     one row per run, for comparison
"""

import os
import sys

import cv2
import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "spatial_alignment"))
import calib_common as cc  # noqa: E402

# ---------------------------------------------------------------------------
# Acceptance limits (engineering targets of this project, not a standard)
# ---------------------------------------------------------------------------
LIMITS = {
    "trembling_px": 0.5,  # fast movement of the marker while the camera is still
    "delay_ms": 5.0,  # delay of the CG layer relative to the camera image
    "lens_error_px": 2.0,  # error change between the reference hold and other holds
    "depth_delay_ms": 17.0,  # delay of the occlusion depth: half a frame at 30 fps
    "edge_strip_px": 5.0,  # background visible beside a person standing still
}

# ---------------------------------------------------------------------------
# Detection and segmentation parameters
# ---------------------------------------------------------------------------
VIRTUAL_MARKER_ID = 49  # the board uses ids 0-43 of the same dictionary
MIN_BOARD_CORNERS = 12
REPEAT_DIFFERENCE = 0.15  # mean grey difference below this = repeated frame
STILL_SPEED_PX_S = 6.0  # board speed below this counts as standing still
MIN_HOLD_S = 1.5  # shortest still period that is analysed
HOLD_MARGIN_S = 0.7  # removed at the start of a hold: smoothing settles here
TREND_WINDOW_S = 2.0  # slower changes than this are drift, not trembling


# ---------------------------------------------------------------------------
# Paths and files
# ---------------------------------------------------------------------------
def run_paths(run):
    data = os.path.join(BASE_DIR, "data")
    out = os.path.join(data, "json_output", "validation")
    json_out = os.path.join(out, run)
    return {
        "raw": os.path.join(data, "raw", "validation"),
        "json_out": json_out,
        "plots": os.path.join(data, "plots", "validation", run),
        "settings": os.path.join(json_out, "settings.json"),
        "frames": os.path.join(json_out, "frames.csv"),
        "stillness": os.path.join(json_out, "stillness.json"),
        "delay": os.path.join(json_out, "delay.json"),
        "lens": os.path.join(json_out, "lens.json"),
        "occlusion": os.path.join(json_out, "occlusion.json"),
        "runs": os.path.join(out, "runs.csv"),
        "compare_plots": os.path.join(data, "plots", "validation"),
    }


def load_plate_lens(dataset):
    """Plate camera matrix and distortion of a calibrated dataset."""
    path = cc.paths(dataset)["calibration"]
    info = cc.load_json(path, f"run_spatial.sh {dataset}")["extrinsics"]
    K = np.asarray(info["plate_camera_matrix"], dtype=np.float64)
    D = np.asarray(info["plate_distortion_coeffs"], dtype=np.float64).reshape(-1)
    return K, D


def load_frames(run):
    """Per-frame measurements, the frame rate and the plate camera matrix."""
    p = run_paths(run)
    settings = cc.load_json(p["settings"], "detect_markers.py")
    if not os.path.isfile(p["frames"]):
        raise SystemExit(
            f"[ERROR] Missing file: {p['frames']}. Run detect_markers.py first."
        )
    return pd.read_csv(p["frames"]), settings


def expected_position(settings):
    """Prefix of the columns with the correct marker position. With the lens
    correction running, the CG layer contains the distortion of the plate lens
    ("seen"); without it, the CG layer is an ideal pinhole image ("target")."""
    on = settings["runtime_settings"].get("lens_correction") == "on"
    return "seen" if on else "target"


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------
def apply_homography(H, point):
    """Projects one board-plane point with a stack of homographies (N, 3, 3)."""
    q = H @ np.array([point[0], point[1], 1.0])
    return q[:, :2] / q[:, 2:]


def distort_pixels(points, K, D):
    """Pinhole pixel positions -> positions in the real (distorted) image."""
    rays = np.column_stack(
        [
            (points[:, 0] - K[0, 2]) / K[0, 0],
            (points[:, 1] - K[1, 2]) / K[1, 1],
            np.ones(len(points)),
        ]
    )
    out = np.full((len(points), 2), np.nan)
    ok = np.isfinite(rays).all(axis=1)
    if ok.any():
        projected, _ = cv2.projectPoints(rays[ok], np.zeros(3), np.zeros(3), K, D)
        out[ok] = projected.reshape(-1, 2)
    return out


# ---------------------------------------------------------------------------
# Time series
# ---------------------------------------------------------------------------
def fill_gaps(t, values, valid):
    """Linear interpolation over frames without a usable measurement."""
    return np.interp(t, t[valid], values[valid])


def moving_average(values, window):
    """Centred moving average with shortened windows at both ends."""
    window = max(1, min(int(window), len(values)))
    kernel = np.ones(window)
    return np.convolve(values, kernel, "same") / np.convolve(
        np.ones(len(values)), kernel, "same"
    )


def find_holds(frames, fps):
    """Still periods as (start, end) frame indices, settling time removed."""
    t = frames["time_s"].to_numpy()
    valid = frames["board_x"].notna().to_numpy() & ~frames["repeated"].to_numpy(bool)
    speed = np.zeros(len(t))
    for axis in ("board_x", "board_y"):
        smooth = moving_average(fill_gaps(t, frames[axis].to_numpy(), valid), 0.3 * fps)
        speed = np.hypot(speed, np.gradient(smooth, t))
    still = np.append(speed < STILL_SPEED_PX_S, False)
    holds, start = [], None
    for i, value in enumerate(still):
        if value and start is None:
            start = i
        elif not value and start is not None:
            first = start if start == 0 else start + int(HOLD_MARGIN_S * fps)
            last = i - int(0.15 * fps)
            if last - first >= MIN_HOLD_S * fps:
                holds.append((first, last))
            start = None
    return holds


def usable(frames):
    """Frames with both objects detected that are not repeats."""
    return (
        frames["marker_x"].notna()
        & frames["target_x"].notna()
        & ~frames["repeated"].astype(bool)
    ).to_numpy()


def verdict(value, limit, uncertainty=0.0):
    """pass or fail; borderline when the uncertainty reaches across the limit."""
    if abs(abs(value) - limit) < uncertainty:
        return "borderline"
    return "pass" if abs(value) <= limit else "fail"


# ---------------------------------------------------------------------------
# Plot style
# ---------------------------------------------------------------------------
COLOURS = {"a": "#257de0", "b": "#f47230"}  # validated for colour-blind readers
INK, INK_SOFT, GRID = "#191919", "#666666", "#e4e4e4"


def new_figure(rows=1, height=4.2, cols=1, **kwargs):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.size": 11,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.titlelocation": "left",
            "axes.edgecolor": GRID,
            "axes.labelcolor": INK_SOFT,
            "axes.titlecolor": INK,
            "xtick.color": INK_SOFT,
            "ytick.color": INK_SOFT,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "axes.axisbelow": True,
            "grid.color": GRID,
            "legend.frameon": False,
        }
    )
    return plt.subplots(
        rows, cols, figsize=(10, height), layout="constrained", **kwargs
    )


def save_figure(fig, folder, name):
    import matplotlib.pyplot as plt

    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)
    print(f"  plot  {os.path.relpath(path, BASE_DIR)}")


def limit_line(ax, value, label, horizontal=True):
    draw = ax.axhline if horizontal else ax.axvline
    draw(value, color=INK_SOFT, linewidth=1.5, linestyle=(0, (4, 3)), label=label)
