"""
analyse_occlusion.py
====================
Measures the timing and the edge of the depth occlusion from a recording in
which a person walks between the camera and a plain, coloured CG plane.

What is measured
----------------
The person must hide the plane. The occlusion cuts a hole into the plane at the
position given by the ZED depth. When that hole does not match the person, the
real background becomes visible between the plane and the person: the strip.

    strip while standing still   edge error of the cut-out (calibration, erosion)
    strip while walking          the same, plus the distance walked during the
                                 delay between the depth and the camera image
    delay = (strip while walking - strip while still) / walking speed

The delay can differ between walks, because the depth and the camera image are
not synchronised. The verdict therefore uses the high end (90th percentile of
the walks), not the median: a delay that is visible in some walks is a fault.

Edge quality, measured while the person stands still:

    roughness    how far the edge of the plane jumps from row to row, after its
                 smooth shape has been removed: jagged edges
    boiling      how far these small deviations change from one video frame to
                 the next, although the person stands: moving edges

A late depth opens the strip on the side the person walks away from.
On the other side the plane covers part of the person; that error has the same
cause but is not measured, because the hidden edge is not visible.

Requirements for the recording
------------------------------
    - Camera on a tripod; the first second shows the scene without the person.
    - A plain, saturated CG colour that does not occur in the scene.
    - A light, colourless pattern behind the plane that extends beyond its
      upper edge, and dark clothes. Only the columns where the pattern is
      visible above the plane are evaluated.
    - Walks in both directions, and at least two seconds of standing still in
      front of the plane.
"""

import argparse
import os
from datetime import datetime

import cv2
import numpy as np
import pandas as pd
from scipy import ndimage

import validation_common as vc
from detect_markers import find_video
from validation_common import cc

MIN_PLANE_SATURATION = 70  # lowest saturation (0-255) of the CG colour
COLOUR_TOLERANCE = 40  # largest channel difference to the CG colour
PATTERN_LEVEL = 58  # grey level above which a colourless pixel is background
PATTERN_SATURATION = 38
BLOCK_ROWS = 30  # rows combined into one strip value (about one pattern block)
MAX_STRIP_PX = 220
WALK_SPEED_PX = 4.0  # px per frame above which the person walks
STAND_SPEED_PX = 1.0  # px per frame below which the person stands
SHAPE_ROWS = 31  # rows over which the shape of the person is taken as smooth
STALL_MS = 80.0  # a strip that implies a longer delay is reported as a stall


def plane_from_clean_frames(capture, fps):
    """CG colour, bounding box and usable columns from the first second."""
    frames = []
    for _ in range(int(fps)):
        ok, image = capture.read()
        if ok:
            frames.append(image)
    if not frames:
        raise SystemExit("[ERROR] The recording could not be read.")
    clean = np.median(np.array(frames[:: max(1, len(frames) // 10)]), axis=0).astype(
        np.uint8
    )
    hsv = cv2.cvtColor(clean, cv2.COLOR_BGR2HSV)
    mask = ((hsv[:, :, 1] > MIN_PLANE_SATURATION) & (hsv[:, :, 2] > 80)).astype(
        np.uint8
    )
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        raise SystemExit("[ERROR] No coloured CG plane found in the first second.")
    largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, w, h, area = stats[largest]
    if area < 0.02 * mask.size:
        raise SystemExit(
            "[ERROR] The coloured CG plane covers less than 2 % of the image."
        )
    colour = np.median(clean[labels == largest], axis=0)

    # Columns with a light pattern above the plane: only there is a gap visible.
    band = clean[max(0, y - 90) : max(1, y - 10), x : x + w]
    light = is_background(band).mean(axis=0) if len(band) else np.zeros(w)
    light = np.convolve(light, np.ones(61) / 61, "same") > 0.15
    columns = np.zeros(clean.shape[1], bool)
    columns[x : x + w] = light
    if columns.sum() < 100:
        raise SystemExit("[ERROR] No light background pattern visible above the plane.")
    return colour, (x, y, w, h), columns


def is_background(image):
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return (grey > PATTERN_LEVEL) & (
        (image.max(axis=2) - image.min(axis=2)) < PATTERN_SATURATION
    )


def strip_width(gap_rows, edges):
    """Background width next to the plane. Dark pattern blocks hide the gap in
    single rows, so the widest value per block is taken, then the median."""
    usable = len(edges) // BLOCK_ROWS * BLOCK_ROWS
    if usable < 4 * BLOCK_ROWS or np.isnan(edges).mean() > 0.3:
        return np.nan, np.nan
    blocks = np.where(np.isnan(edges), np.nan, gap_rows)[:usable].reshape(
        -1, BLOCK_ROWS
    )
    blocks = blocks[~np.isnan(blocks).all(axis=1)]
    return float(np.median(np.nanmax(blocks, axis=1))), float(np.nanmedian(edges))


def edge_detail(edges):
    """Small deviations of the plane edge from its smooth shape, per row."""
    known = np.isfinite(edges)
    if known.mean() < 0.7:
        return np.full(len(edges), np.nan)
    rows = np.arange(len(edges))
    filled = np.interp(rows, rows[known], edges[known])
    detail = filled - ndimage.median_filter(filled, SHAPE_ROWS)
    detail[~known] = np.nan
    return detail


def measure_frame(patch, colour):
    """Strip width, plane edge and edge detail on both sides of the person."""
    plane = (
        np.abs(patch.astype(np.int16) - colour.astype(np.int16)).max(axis=2)
        < COLOUR_TOLERANCE
    )
    hole = ~plane
    columns = np.flatnonzero(hole.mean(axis=0) > 0.3)
    if hole.mean() < 0.05 or len(columns) == 0:
        return [np.nan] * 4, [np.full(len(patch), np.nan)] * 2
    middle = int(np.median(columns))
    background = is_background(patch)
    values, details = [], []
    for side in (-1, 1):
        view = slice(None, middle + 1) if side < 0 else slice(middle, None)
        h, b = hole[:, view], background[:, view]
        if side < 0:
            h, b = h[:, ::-1], b[:, ::-1]
        # Distance from the middle of the person to the plane, per row.
        reach = np.argmin(h, axis=1).astype(float)
        reach[h.all(axis=1) | ~h[:, 0]] = np.nan
        distance = reach[:, None] - np.arange(h.shape[1])[None, :]
        inside = b & (distance > 0) & (distance <= MAX_STRIP_PX)
        gap = np.where(inside, distance, 0).max(axis=1)
        width, edge = strip_width(gap, reach)
        values += [width, middle + side * edge]
        details.append(edge_detail(reach))
    return values, details


def percentile_95(values):
    values = np.abs(values[np.isfinite(values)])
    return float(np.percentile(values, 95)) if len(values) >= 100 else np.nan


def main():
    parser = argparse.ArgumentParser(
        description="Delay and edge error of the depth occlusion."
    )
    parser.add_argument("--run", required=True)
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    args = parser.parse_args()
    settings = {}
    for item in args.set:
        key, separator, value = item.partition("=")
        if not separator or not key.strip():
            raise SystemExit(f"[ERROR] --set expects KEY=VALUE, got '{item}'")
        settings[key.strip()] = value.strip()

    p = vc.run_paths(args.run)
    video = find_video(p["raw"], args.run)
    capture = cv2.VideoCapture(video)
    fps = capture.get(cv2.CAP_PROP_FPS)
    colour, (x, y, w, h), columns = plane_from_clean_frames(capture, fps)
    capture.release()
    top, bottom = int(y + 0.3 * h), int(y + 0.95 * h)
    left, right = x + 10, x + w - 10
    print(
        f"  CG plane {w} x {h} px, evaluated columns {np.flatnonzero(columns)[0]}"
        f"-{np.flatnonzero(columns)[-1]}"
    )

    capture = cv2.VideoCapture(video)
    rows, previous = [], None
    last_details = None
    while True:
        ok, image = capture.read()
        if not ok:
            break
        patch = image[top:bottom, left:right]
        small = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        change = (
            np.inf if previous is None else float(cv2.absdiff(small, previous).mean())
        )
        previous = small
        repeated = change < vc.REPEAT_DIFFERENCE
        values, details = measure_frame(patch, colour)
        quality = []
        for number, detail in enumerate(details):
            moved = (
                np.nan
                if last_details is None
                else percentile_95(detail - last_details[number])
            )
            quality += [percentile_95(detail), moved]
        if not repeated:
            last_details = details
        rows.append(
            (
                len(rows),
                len(rows) / fps,
                repeated,
                *values,
                *quality,
            )
        )
        if len(rows) % 600 == 0:
            print(f"  {len(rows)} frames")
    capture.release()
    frames = pd.DataFrame(
        rows,
        columns=[
            "frame",
            "time_s",
            "repeated",
            "strip_left_px",
            "edge_left",
            "strip_right_px",
            "edge_right",
            "rough_left_px",
            "boil_left_px",
            "rough_right_px",
            "boil_right_px",
        ],
    )
    frames[["edge_left", "edge_right"]] += left

    samples = []
    for side, direction in (("left", 1), ("right", -1)):
        # The person's own edge: the plane edge moved inwards by the strip.
        strip = frames[f"strip_{side}_px"].to_numpy()
        plane_edge = frames[f"edge_{side}"].to_numpy()
        person = plane_edge + direction * strip
        ok = np.isfinite(person) & ~frames["repeated"].to_numpy(bool)
        for index in np.flatnonzero(ok):
            near = np.arange(max(0, index - 4), min(len(frames), index + 5))
            near = near[ok[near]]
            if (
                len(near) < 5
                or not columns[int(np.clip(plane_edge[index], 0, len(columns) - 1))]
            ):
                continue
            speed = np.polyfit(near, person[near], 1)[0]
            samples.append((index, side, strip[index], speed, speed * direction))
    data = pd.DataFrame(
        samples, columns=["frame", "side", "strip_px", "speed_px", "away_px"]
    )
    standing = data[data["speed_px"].abs() < STAND_SPEED_PX]
    walking = data[data["away_px"] > WALK_SPEED_PX].copy()
    if len(standing) < fps or len(walking) < 10:
        raise SystemExit(
            f"[ERROR] Not enough usable frames: standing {len(standing)}, walking {len(walking)}."
        )
    still = standing.groupby("side")["strip_px"].median()
    quality = {
        name: float(
            np.nanmedian(
                np.concatenate(
                    [
                        frames.loc[part["frame"], f"{name}_{side}_px"].to_numpy()
                        for side, part in standing.groupby("side")
                    ]
                )
            )
        )
        for name in ("rough", "boil")
    }
    base = walking["side"].map(still).fillna(standing["strip_px"].median())
    walking["delay_ms"] = (walking["strip_px"] - base) / walking["away_px"] / fps * 1000

    walking = walking.sort_values("frame")
    walking["pass"] = (walking["frame"].diff() > fps / 2).cumsum() + 1
    passes = []
    for number, part in walking.groupby("pass"):
        if len(part) < 5:
            continue
        passes.append(
            {
                "pass": int(number),
                "start_s": round(part["frame"].iloc[0] / fps, 2),
                "direction": "right" if part["side"].iloc[0] == "left" else "left",
                "frames": len(part),
                "speed_px_per_frame": round(float(part["away_px"].median()), 1),
                "strip_px": round(float(part["strip_px"].median()), 1),
                "delay_ms": round(float(part["delay_ms"].median()), 1),
            }
        )
    stalls = walking[walking["delay_ms"] > STALL_MS]
    worst = walking.loc[walking["strip_px"].idxmax()]
    per_pass = np.array([q["delay_ms"] for q in passes])
    if not len(per_pass):
        raise SystemExit("[ERROR] No walk of at least 5 usable frames was found.")
    delay = float(np.median(per_pass))
    high = float(np.percentile(per_pass, 90))
    spread = float(np.std(per_pass, ddof=1)) if len(per_pass) > 1 else 0.0
    edge = float(still.max())
    result = {
        "strip_standing_px": round(edge, 1),
        "strip_standing_by_side_px": {k: round(float(v), 1) for k, v in still.items()},
        "strip_verdict": vc.verdict(edge, vc.LIMITS["edge_strip_px"]),
        "edge_roughness_px": round(quality["rough"], 2),
        "edge_boiling_px": round(quality["boil"], 2),
        "depth_delay_median_ms": round(delay, 1),
        "depth_delay_high_ms": round(high, 1),
        "depth_delay_spread_ms": round(spread, 1),
        "depth_delay_range_ms": [float(per_pass.min()), float(per_pass.max())],
        "delay_verdict": vc.verdict(high, vc.LIMITS["depth_delay_ms"]),
        "strip_walking_px": round(float(walking["strip_px"].median()), 1),
        "strip_largest_px": round(float(worst["strip_px"]), 1),
        "strip_largest_at_s": round(float(worst["frame"]) / fps, 2),
        "frames_above_stall_limit": int(len(stalls)),
        "stall_times_s": sorted({round(f / fps, 1) for f in stalls["frame"]}),
        "limits": {k: vc.LIMITS[k] for k in ("edge_strip_px", "depth_delay_ms")},
        "passes": passes,
    }
    os.makedirs(p["json_out"], exist_ok=True)
    frames.round(2).to_csv(p["frames"], index=False)
    cc.save_json(p["occlusion"], result)
    cc.save_json(
        p["settings"],
        {
            "run": args.run,
            "test": "occlusion",
            "analysed": datetime.now().isoformat(timespec="seconds"),
            "video": os.path.basename(video),
            "fps": fps,
            "runtime_settings": settings,
            "cg_colour_bgr": colour.tolist(),
            "cg_plane_px": [int(v) for v in (x, y, w, h)],
            "frames": len(frames),
            "repeated_frames": int(frames["repeated"].sum()),
        },
    )

    print(
        f"  strip while standing {edge:.1f} px (limit {vc.LIMITS['edge_strip_px']:g}): {result['strip_verdict']}"
    )
    print(
        f"  edge while standing: roughness {quality['rough']:.1f} px, "
        f"boiling {quality['boil']:.1f} px (95 % of the rows are below)"
    )
    for q in passes:
        print(
            f"  pass {q['pass']:2d} at {q['start_s']:6.1f} s to the {q['direction']:5s} | "
            f"{q['speed_px_per_frame']:5.1f} px/frame | strip {q['strip_px']:5.1f} px | delay {q['delay_ms']:5.0f} ms"
        )
    print(
        f"  depth delay: typical {delay:.0f} ms, high end {high:.0f} ms "
        f"(limit {vc.LIMITS['depth_delay_ms']:g}): {result['delay_verdict']}"
    )
    print(
        f"  largest strip {worst['strip_px']:.0f} px at {result['strip_largest_at_s']} s"
    )

    fig, axes = vc.new_figure(rows=2, height=7.0)
    slope = np.array([0, walking["away_px"].max() * 1.05])
    axes[0].scatter(
        walking["away_px"],
        walking["strip_px"],
        s=18,
        color=vc.COLOURS["a"],
        alpha=0.4,
        linewidths=0,
        label="Video frames while walking",
    )
    axes[0].plot(
        slope,
        edge + slope,
        color=vc.COLOURS["b"],
        linewidth=2,
        label="Strip if the depth is one frame late",
    )
    axes[0].set_title("Width of the background strip beside the person")
    axes[0].set_xlabel("Walking speed in the image (px per frame)")
    axes[0].set_ylabel("Strip (px)")
    axes[0].legend(loc="upper left")
    axes[1].bar(range(len(passes)), per_pass, width=0.45, color=vc.COLOURS["a"])
    vc.limit_line(
        axes[1],
        vc.LIMITS["depth_delay_ms"],
        f"Limit {vc.LIMITS['depth_delay_ms']:g} ms",
    )
    axes[1].set_xticks(
        range(len(passes)), [f"{q['start_s']:.0f} s\n{q['direction']}" for q in passes]
    )
    axes[1].grid(axis="x", visible=False)
    axes[1].set_ylim(
        min(0, per_pass.min() * 1.2),
        max(per_pass.max(), vc.LIMITS["depth_delay_ms"]) * 1.25,
    )
    axes[1].set_title("Depth delay in each walk, with start time and walking direction")
    axes[1].set_ylabel("Delay (ms)")
    axes[1].legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), borderaxespad=0.2)
    vc.save_figure(fig, p["plots"], "occlusion_delay.png")

    capture = cv2.VideoCapture(video)
    capture.set(cv2.CAP_PROP_POS_FRAMES, int(worst["frame"]))
    ok, image = capture.read()
    capture.release()
    if ok:
        path = os.path.join(p["plots"], "occlusion_largest_strip.jpg")
        cv2.imwrite(path, image, [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(f"  image {os.path.relpath(path, vc.BASE_DIR)}")


if __name__ == "__main__":
    main()
