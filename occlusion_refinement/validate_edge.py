# occlusion_refinement/validate_edge.py
#
# Edge test: applies the steps of the live occlusion to one recorded scene and
# measures after each step how well the cut-out fits the visible object.
#
# Input: data/raw/edge/<run>/
#   snapshot.npz   depth frames from the camera rig, rig and scene at rest:
#                  curl "http://<rig>:2002/snapshot?frames=10" -o snapshot.npz
#   plate.png      the plate image of the same scene, without CG
#
# Steps (the same calculations as in the Unreal materials)
#   projected      depth projected into the plate camera, 5 x 5 median
#   cleaned        depth cleaned before the projection (M_ZED_DepthClean)
#   guided         guided filter, feather and sharpening on top (MatteRefine)
#
# A flat virtual surface at --cg-depth takes the place of the CG. The matte is
# 0 where the real object is in front of it and 1 where the surface is visible.
#
# Reference: the outline of the object in the plate, found with GrabCut
# (Rother et al., 2004). It decides from colour alone inside a band of BAND_PX
# around the cleaned matte. The guided filter uses the same plate image, so the
# reference is not fully independent of the last step. reference.jpg shows it
# and has to be checked by eye: a wrong outline makes all values useless.
#
# Results
#   offset     mean distance from the reference (positive: cut-out too large)
#   error95    distance that 95 % of the outline stays below
#   roughness  spread of the distance after removing its slow changes
#   flicker    share of pixels in the band that change sides between two depth
#              frames, although nothing moves
#
# The video compression of the depth stream is replaced by JPEG. The live
# system is measured with run_validation.sh --occlusion.

import argparse
import json
import os

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import ndimage as ndi

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1920, 1080
Z_MIN, Z_MAX = 0.5, 6.0  # depth range of the stream in metres
CODE_MAX = 235.0  # highest valid code, 255 = missing
JPEG_QUALITY = 90
BAND_PX = 20
SOFTNESS_M = 0.02  # EdgeSoftness of the matte material
STEPS = ("projected", "cleaned", "guided")
LUMA = np.array([0.114, 0.587, 0.299], np.float32)  # BGR


def arguments():
    p = argparse.ArgumentParser(description="Edge test of the occlusion steps.")
    p.add_argument("--run", required=True)
    p.add_argument("--calibration", default="dataset_06")
    p.add_argument("--cg-depth", type=float, default=3.5, help="metres")
    p.add_argument(
        "--region",
        type=int,
        nargs=4,
        metavar=("X0", "Y0", "X1", "Y1"),
        default=(0, 0, W, H),
        help="part of the plate to evaluate",
    )
    p.add_argument(
        "--trim",
        type=int,
        nargs=4,
        metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"),
        default=(0, 0, 0, 0),
        help="borders to cut from plate.png (screenshot)",
    )
    p.add_argument("--radius", type=int, default=12, help="GuideRadius_px")
    p.add_argument("--eps", type=float, default=0.0003, help="GuideEps")
    p.add_argument("--sharpen", type=float, default=0.5, help="MatteSharpen")
    p.add_argument("--frames", type=int, default=4, help="depth frames used")
    return p.parse_args()


def stream(depth):
    """Depth in metres -> 8-bit codes, compressed and decoded. NaN = missing."""
    codes = np.floor(
        np.clip((np.nan_to_num(depth, nan=Z_MIN) - Z_MIN) / (Z_MAX - Z_MIN), 0, 1)
        * CODE_MAX
        + 0.5
    )
    codes[np.isnan(depth)] = 255
    video = np.round(16 + 219 / 255 * codes).astype(np.uint8)
    video = cv2.imdecode(
        cv2.imencode(".jpg", video, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])[1], 0
    )
    codes = np.round(np.clip((video.astype(np.float32) - 16) * 255 / 219, 0, 255))
    return np.where(codes > 245, np.nan, np.minimum(codes, CODE_MAX))


def metres(codes):
    return Z_MIN + codes / CODE_MAX * (Z_MAX - Z_MIN)


def shifted(image, radius, stride):
    """All copies of an image shifted within a window; borders are repeated."""
    pad = radius * stride
    big = np.pad(image, pad, mode="edge")
    h, w = image.shape
    return np.stack(
        [
            big[
                pad + j * stride : pad + j * stride + h,
                pad + i * stride : pad + i * stride + w,
            ]
            for j in range(-radius, radius + 1)
            for i in range(-radius, radius + 1)
        ]
    )


def clean(codes):
    """M_ZED_DepthClean: outline pixels join one side, surfaces are averaged."""
    s = shifted(np.where(np.isnan(codes), -1, codes).astype(np.float32), 3, 3)
    own = s[24]
    valid = s >= 0
    near_end = np.where(valid, s, 1000).min(0)
    far_end = np.where(valid, s, -1).max(0)
    middle = 0.5 * (near_end + far_end)
    near = valid & (s < middle)
    far = valid & ~near
    n_near, n_far = near.sum(0), far.sum(0)
    near_mean = (s * near).sum(0) / np.maximum(n_near, 1)
    far_mean = (s * far).sum(0) / np.maximum(n_far, 1)
    edge = (far_end - near_end > 15) & (n_near >= 3) & (n_far >= 3)
    is_near = np.where(own >= 0, own < middle, n_near > n_far)
    reference = np.where(own >= 0, own, np.where(n_near > n_far, near_mean, far_mean))
    same = valid & (np.abs(s - reference) <= 4)
    count = same.sum(0)
    surface = np.where(count > 0, (s * same).sum(0) / np.maximum(count, 1), reference)
    out = np.where(edge, np.where(is_near, near_mean, far_mean), surface)
    return np.where(valid.sum(0) < 3, np.nan, out)


def plate_rays(cal, region):
    """Viewing direction of every plate pixel, lens distortion removed."""
    K = np.array(
        [
            [cal["Plate_FX"], 0, cal["Plate_CX"]],
            [0, cal["Plate_FY"], cal["Plate_CY"]],
            [0, 0, 1],
        ]
    )
    x0, y0, x1, y1 = region
    xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    points = np.stack([xs, ys], -1).reshape(-1, 1, 2).astype(np.float64)
    points = cv2.undistortPoints(
        points, K, np.array(cal["Plate_Distortion_k1_k2_p1_p2_k3"])
    )
    return np.dstack([points.reshape(*xs.shape, 2), np.ones(xs.shape)])


def project(depth, rays, cal, steps=64, refine=6):
    """M_ZED_DepthReproject: follows each ray until it meets the depth map."""
    R = np.array([cal["R_Row0"], cal["R_Row1"], cal["R_Row2"]])
    T = np.array(cal["T_Metres"])
    fx, fy, cx, cy = (cal[k] for k in ("ZED_FX", "ZED_FY", "ZED_CX", "ZED_CY"))
    a, b = (rays @ R).astype(np.float32), (-(T @ R)).astype(np.float32)
    shape = a.shape[:2]

    def sample(w):
        p = a * (1 / np.broadcast_to(w, shape))[..., None] + b
        z = np.maximum(p[..., 2], 1e-6)
        u = np.floor(fx * p[..., 0] / z + cx + 0.5)
        v = np.floor(fy * p[..., 1] / z + cy + 0.5)
        inside = (p[..., 2] > 0.05) & (u >= 0) & (u < W) & (v >= 0) & (v < H)
        s = depth[np.clip(v, 0, H - 1).astype(int), np.clip(u, 0, W - 1).astype(int)]
        inside &= np.isfinite(s)
        # Depth of this surface point as seen from the plate camera.
        plate_z = ((u - cx) / fx * R[2, 0] + (v - cy) / fy * R[2, 1] + R[2, 2]) * s + T[
            2
        ]
        return inside, np.where(inside, p[..., 2] - s, -1), np.where(inside, plate_z, 0)

    near, far = 1 / Z_MIN, 1 / Z_MAX
    found, w_hit = np.zeros(shape, bool), np.full(shape, far, np.float32)
    gap, w_before = np.zeros(shape), np.full(shape, near, np.float32)
    last, last_ok = np.zeros(shape), np.zeros(shape, bool)
    previous = near
    for i in range(steps + 1):
        w = near + (far - near) * i / steps
        inside, f, plate_z = sample(w)
        hit = inside & (f >= 0) & ~found
        w_hit[hit], gap[hit], w_before[hit] = w, f[hit], previous
        found |= hit
        before = inside & ~found
        last[before], previous = plate_z[before], w
        last_ok |= before
    for _ in range(refine):
        w = 0.5 * (w_before + w_hit)
        inside, f, plate_z = sample(w)
        hit = inside & (f >= 0) & found
        w_hit[hit], gap[hit] = w[hit], f[hit]
        before = found & ~hit
        w_before[before] = w[before]
        before &= inside
        last[before] = plate_z[before]
        last_ok |= before
    z = np.where(found, 1 / w_hit, Z_MAX)
    behind = found & (gap > 0.08 + 0.05 * z) & last_ok
    return np.where(behind, last, z)


def matte_of(z, cg_depth):
    return np.clip((z - cg_depth) / SOFTNESS_M, 0, 1).astype(np.float32)


def smooth_surface(z):
    """M_ZED_DepthMedian: 5 x 5 median, then the average of similar samples."""
    m = ndi.median_filter(z, 5)
    s = shifted(z.astype(np.float32), 3, 2)
    same = np.abs(s - m) <= 0.015 * (Z_MAX - Z_MIN)
    return ((s * same).sum(0) + m) / (same.sum(0) + 1)


def refine_matte(matte, plate, args):
    """MatteRefine: guided filter, 3 x 3 feather, sharpening."""
    v = plate.astype(np.float32) / 255
    linear = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    guide = np.power(linear @ LUMA, 1 / 2.2).astype(np.float32)
    stride = 3 if args.radius > 8 else 2 if args.radius > 4 else 1
    taps = args.radius // stride
    I, P = shifted(guide, taps, stride), shifted(matte, taps, stride)
    mean_i, mean_p = I.mean(0), P.mean(0)
    slope = ((I * P).mean(0) - mean_i * mean_p) / (
        (I * I).mean(0) - mean_i**2 + args.eps
    )
    q = np.clip(slope * (guide - mean_i) + mean_p, 0, 1)
    q = ndi.uniform_filter(q, 3)
    half = max(0.5 * (1 - args.sharpen), 0.02)
    t = np.clip((q - 0.5 + half) / (2 * half), 0, 1)
    return t * t * (3 - 2 * t)


def reference_outline(plate, matte):
    """Object mask from the plate. Only a band around the matte is undecided."""
    inside = (matte < 0.5).astype(np.uint8)
    inside = ndi.binary_opening(inside, iterations=3)
    distance = signed_distance(inside)
    mask = np.where(distance > 0, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype(np.uint8)
    mask[distance > BAND_PX] = cv2.GC_FGD
    mask[distance < -BAND_PX] = cv2.GC_BGD
    # Brighter shadows, so that dark clothes separate from a dark wall.
    lifted = (255 * (plate / 255.0) ** 0.5).astype(np.uint8)
    cv2.grabCut(
        lifted,
        mask,
        None,
        np.zeros((1, 65)),
        np.zeros((1, 65)),
        8,
        cv2.GC_INIT_WITH_MASK,
    )
    result = np.isin(mask, (cv2.GC_FGD, cv2.GC_PR_FGD))
    result = ndi.binary_opening(ndi.binary_closing(result, iterations=3), iterations=3)
    return result | (distance > BAND_PX), np.abs(distance) <= BAND_PX


def signed_distance(mask):
    return ndi.distance_transform_edt(mask) - ndi.distance_transform_edt(
        ~mask.astype(bool)
    )


def outline(mask):
    """Longest outline of a mask as ordered points, image borders left out."""
    lines = cv2.findContours(
        mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )[0]
    points = max(lines, key=len)[:, 0]
    h, w = mask.shape
    keep = (
        (points[:, 0] > 2)
        & (points[:, 0] < w - 3)
        & (points[:, 1] > 2)
        & (points[:, 1] < h - 3)
    )
    return points[keep]


def measure(matte, reference):
    points = outline(matte < 0.5)
    distance = -signed_distance(reference)[points[:, 1], points[:, 0]]
    distance = distance[np.abs(distance) <= 2 * BAND_PX]
    rough = distance - ndi.uniform_filter1d(distance, 61)
    return {
        "offset_px": round(float(distance.mean()), 2),
        "error95_px": round(float(np.percentile(np.abs(distance), 95)), 2),
        "roughness_px": round(float(rough.std()), 2),
    }


def main():
    args = arguments()
    folder = os.path.join(BASE, "data", "raw", "edge", args.run)
    out_json = os.path.join(BASE, "data", "json_output", "edge", args.run)
    out_plots = os.path.join(BASE, "data", "plots", "edge", args.run)
    calibration = os.path.join(
        BASE, "data", "json_output", args.calibration, "spatial_calibration.json"
    )
    snapshot, picture = os.path.join(folder, "snapshot.npz"), os.path.join(
        folder, "plate.png"
    )
    for path in (calibration, snapshot, picture):
        if not os.path.isfile(path):
            raise SystemExit(f"[ERROR] Missing file: {os.path.relpath(path, BASE)}")
    with open(calibration) as f:
        cal = json.load(f)["runtime"]
    depth = np.load(snapshot)["depth_mm"].astype(np.float32) / 1000
    depth[depth == 0] = np.nan
    depth = depth[: max(2, args.frames)]
    image = cv2.imread(picture)
    left, y_cut, right, bottom = args.trim
    image = image[y_cut : image.shape[0] - bottom, left : image.shape[1] - right]
    if abs(image.shape[1] / image.shape[0] - W / H) > 0.01:
        raise SystemExit(
            f"[ERROR] plate.png is {image.shape[1]} x {image.shape[0]}, not 16:9. Use --trim."
        )
    x0, y0, x1, y1 = args.region
    plate = cv2.resize(image, (W, H), interpolation=cv2.INTER_LANCZOS4)[y0:y1, x0:x1]
    rays = plate_rays(cal, args.region)

    mattes = {step: [] for step in STEPS}
    for number, frame in enumerate(depth, 1):
        print(f"  depth frame {number} of {len(depth)}", flush=True)
        codes = stream(cv2.resize(frame, (W, H), interpolation=cv2.INTER_NEAREST))
        z = ndi.median_filter(project(metres(codes), rays, cal), 5)
        mattes["projected"].append(matte_of(z, args.cg_depth))
        z = smooth_surface(project(metres(clean(codes)), rays, cal))
        mattes["cleaned"].append(matte_of(z, args.cg_depth))
        mattes["guided"].append(refine_matte(mattes["cleaned"][-1], plate, args))

    first = mattes["cleaned"][0]
    if not 0.01 < (first < 0.5).mean() < 0.99:
        raise SystemExit(
            "[ERROR] The virtual surface hides all or nothing. Change --cg-depth or --region."
        )
    reference, band = reference_outline(plate, first)
    results = {}
    for step in STEPS:
        sides = np.stack([m < 0.5 for m in mattes[step]])
        results[step] = measure(mattes[step][0], reference)
        results[step]["flicker_percent"] = round(
            100 * float((sides[1:] != sides[:-1])[:, band].mean()), 2
        )

    os.makedirs(out_json, exist_ok=True)
    os.makedirs(out_plots, exist_ok=True)
    with open(os.path.join(out_json, "edge.json"), "w") as f:
        json.dump(
            {"run": args.run, "settings": vars(args), "steps": results}, f, indent=2
        )

    lifted = np.clip(plate * 1.8, 0, 255).astype(np.uint8)
    lines = cv2.findContours(
        reference.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )[0]
    cv2.imwrite(
        os.path.join(out_plots, "reference.jpg"),
        cv2.drawContours(lifted.copy(), lines, -1, (0, 200, 0), 1),
    )
    height = 9.0 * plate.shape[0] / plate.shape[1] + 0.5
    fig, axes = plt.subplots(
        len(STEPS), 1, figsize=(9, height * len(STEPS)), layout="constrained"
    )
    titles = (
        "Projected without cleaning",
        "Cleaned before the projection",
        "With guided filter",
    )
    print(f"\n  {'step':<12}{'offset':>9}{'95 %':>9}{'roughness':>11}{'flicker':>9}")
    for ax, step, title in zip(axes, STEPS, titles):
        r = results[step]
        print(
            f"  {step:<12}{r['offset_px']:>6.2f} px{r['error95_px']:>6.2f} px{r['roughness_px']:>8.2f} px{r['flicker_percent']:>7.2f} %"
        )
        m = mattes[step][0][..., None]
        shown = lifted * (1 - m) + np.array([242, 186, 127]) * m
        ax.imshow(shown[..., ::-1].astype(np.uint8), interpolation="lanczos")
        ax.set_title(
            f"{title}: 95 % within {r['error95_px']:.1f} px, roughness {r['roughness_px']:.2f} px",
            loc="left",
        )
        ax.axis("off")
    fig.savefig(os.path.join(out_plots, "edge_steps.png"), dpi=200)
    print(
        f"\n  Results: {os.path.relpath(out_json, BASE)}\n  Plots:   {os.path.relpath(out_plots, BASE)}"
    )


if __name__ == "__main__":
    main()
