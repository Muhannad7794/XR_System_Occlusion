#!/bin/bash
# Copies the plots shown in README.md from data/plots/ (not tracked by Git)
# into docs/assets/ (tracked), so that GitHub can display them.
#
# Usage:
#   ./collect_readme_assets.sh [spatial_dataset] [kinematics_dataset] [occlusion_dataset]
# Defaults:
#   ./collect_readme_assets.sh dataset_06 dataset_01 dataset_01
#
# The system validation figures come from several runs and are copied on their own:
#   ./collect_readme_assets.sh --validation [smoothing_on_run] [smoothing_off_run] [holds_run] [corrected_run] [occlusion_run]
# Defaults:
#   --validation trial2_offset0_smoothing-on trial3_offset0_smoothing-off test_03_edges test_03_edges_wired_setUp G_1
#
# The figure of the edge test:
#   ./collect_readme_assets.sh --edge [run]      (default: jacket)
#
# The spatial dataset also provides the temporal alignment plots, because the
# README shows both phases for the same recording. Missing plots are reported
# and skipped; the script never deletes anything.

MISSING=0

copy() {
  local src=$1
  local dst=$2
  if [ -f "$src" ]; then
    mkdir -p "$(dirname "$dst")"
    cp "$src" "$dst"
    echo "  copied  $src"
  else
    echo "  MISSING $src"
    MISSING=$((MISSING + 1))
  fi
}

finish() {
  echo ""
  if [ "$MISSING" -gt 0 ]; then
    echo "$MISSING file(s) missing. Run the phase that produces them, or pass another name."
    exit 1
  fi
  echo "The figures are in docs/assets/. Add them with: git add docs/assets"
  exit 0
}

if [ "$1" = "--validation" ]; then
  ON=${2:-trial2_offset0_smoothing-on}
  OFF=${3:-trial3_offset0_smoothing-off}
  HOLDS=${4:-test_03_edges}
  CORRECTED=${5:-test_03_edges_wired_setUp}
  WALKS=${6:-G_1}
  PLOTS=data/plots/validation
  ASSETS=docs/assets/validation
  echo "System validation (smoothing on: $ON, smoothing off: $OFF, holds: $HOLDS, lens corrected: $CORRECTED, occlusion: $WALKS)"
  copy "$PLOTS/$OFF/composite_frame.jpg" "$ASSETS/composite_frame.jpg"
  for f in delay_over_time delay_against_speed; do
    copy "$PLOTS/$ON/$f.png" "$ASSETS/${f}_smoothing_on.png"
    copy "$PLOTS/$OFF/$f.png" "$ASSETS/${f}_smoothing_off.png"
  done
  copy "$PLOTS/$HOLDS/lens_error.png" "$ASSETS/lens_error.png"
  copy "$PLOTS/$HOLDS/stillness.png" "$ASSETS/stillness.png"
  copy "$PLOTS/$CORRECTED/lens_error.png" "$ASSETS/lens_error_corrected.png"
  copy "$PLOTS/$WALKS/occlusion_delay.png" "$ASSETS/occlusion_delay.png"
  copy "$PLOTS/comparison.png" "$ASSETS/comparison.png"
  copy "data/json_output/validation/runs.csv" "$ASSETS/runs.csv"
  finish
fi

if [ "$1" = "--edge" ]; then
  RUN=${2:-jacket}
  echo "Edge test ($RUN)"
  copy "data/plots/edge/$RUN/edge_steps.png" "docs/assets/occlusion/edge_steps.png"
  finish
fi

SPATIAL=${1:-dataset_06}
KINEMATICS=${2:-dataset_01}
OCCLUSION=${3:-dataset_01}

echo "Temporal alignment ($SPATIAL)"
for f in sync_luma sync_correlation sync_drift sync_residuals; do
  copy "data/plots/$SPATIAL/sync/$f.png" "docs/assets/temporal/$f.png"
done
copy "data/plots/$SPATIAL/drift_comparison.jpg" "docs/assets/temporal/drift_comparison.jpg"

echo "Spatial alignment ($SPATIAL)"
for f in detection_timeline plate_intrinsics_models plate_intrinsics_coverage \
         plate_runtime_displacement pair_selection_features reprojection_error_analysis \
         error_vs_distance bias_vs_inverse_distance depth_scale_check \
         error_across_plate_frame corner_coverage_plate_rgb corner_coverage_zed_rgb; do
  copy "data/plots/$SPATIAL/spatial/$f.png" "docs/assets/spatial/$f.png"
done

echo "Kinematics ($KINEMATICS)"
for f in 1Euro_noise_reduction_right_wrist_x 1Euro_noise_reduction_spine_2_y lma_expansiveness; do
  copy "data/plots/$KINEMATICS/kinematics/$f.png" "docs/assets/kinematics/$f.png"
done

echo "Occlusion refinement ($OCCLUSION)"
for f in confidence_gating_rejection_rate rejection_frequency_map; do
  copy "data/plots/$OCCLUSION/occlusion/$f.png" "docs/assets/occlusion/$f.png"
done
# First sample figure, saved under a fixed name for the README.
SAMPLE=$(ls data/plots/$OCCLUSION/occlusion/samples/sample_*.png 2>/dev/null | head -n 1)
copy "${SAMPLE:-data/plots/$OCCLUSION/occlusion/samples/sample_*.png}" "docs/assets/occlusion/sample_example.png"

finish
