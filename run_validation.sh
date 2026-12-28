#!/bin/bash
# System validation: measures the error of the complete live system from a
# recording of the final composite (real ChArUco board + virtual marker).
#
# Usage:
#   ./run_validation.sh <run> [--calibration DATASET] [--set KEY=VALUE ...] [--skip-detection]
#   ./run_validation.sh <run> --occlusion [--set KEY=VALUE ...]
#   ./run_validation.sh --compare [run ...]
#
# The recording must be data/raw/validation/<run>.mp4 (or .mkv). It should start
# with a few seconds of standing still, followed by slow pans. Holding still at
# the centre, halfway and at the edge adds the lens error.
#
# --calibration DATASET  Spatial calibration of the plate camera (default: dataset_06).
# --set KEY=VALUE        Runtime setting stored with the run, e.g. smoothing=off.
# --skip-detection       Reuse the detections and repeat only the analysis.
# --occlusion            Occlusion test: a person walks between the camera and a
#                        plain coloured CG plane. No board or marker is needed.
# --compare              Table and figure of all runs, or of the named runs.

usage() {
  grep '^#' "$0" | sed -n '2,23p' | cut -c3-
  exit 1
}

cd "$(dirname "$0")" || exit 1

if [ "$1" = "--compare" ]; then
  shift
  if [ $# -gt 0 ]; then
    python3 system_validation/compare_runs.py --runs "$@"
  else
    python3 system_validation/compare_runs.py
  fi
  exit $?
fi

RUN=""
CALIBRATION="dataset_06"
DETECT=1
OCCLUSION=0
SETTINGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --calibration) [ -n "$2" ] || usage; CALIBRATION=$2; shift 2 ;;
    --set) [ -n "$2" ] || usage; SETTINGS+=(--set "$2"); shift 2 ;;
    --skip-detection) DETECT=0; shift ;;
    --occlusion) OCCLUSION=1; shift ;;
    -*) echo "Unknown option: $1"; usage ;;
    *) [ -z "$RUN" ] || usage; RUN=$1; shift ;;
  esac
done
[ -n "$RUN" ] || usage

run_step() {
  echo ""
  echo "$1"
  shift
  "$@" || { echo "[ERROR] Step failed: $*"; exit 1; }
}

if [ "$OCCLUSION" -eq 1 ]; then
  run_step "[1/1] Occlusion: strip beside the person and depth delay ($RUN)..." \
    python3 system_validation/analyse_occlusion.py --run "$RUN" "${SETTINGS[@]}"
  echo ""
  echo " Results: data/json_output/validation/$RUN/"
  echo " Plots:   data/plots/validation/$RUN/"
  exit 0
fi

echo "===================================================="
echo " System Validation: $RUN"
echo " Lens calibration:  $CALIBRATION"
echo "===================================================="

if [ "$DETECT" -eq 1 ]; then
  rm -f "data/json_output/validation/$RUN/"{stillness,delay,lens}.json
  run_step "[1/4] Detecting the board and the virtual marker..." \
    python3 system_validation/detect_markers.py --run "$RUN" --calibration "$CALIBRATION" "${SETTINGS[@]}"
fi
run_step "[2/4] Trembling while still..." \
  python3 system_validation/analyse_stillness.py --run "$RUN"
run_step "[3/4] Delay while panning..." \
  python3 system_validation/analyse_delay.py --run "$RUN"
run_step "[4/4] Error across the image..." \
  python3 system_validation/analyse_lens.py --run "$RUN"

echo ""
echo " Results: data/json_output/validation/$RUN/"
echo " Plots:   data/plots/validation/$RUN/"
echo " Compare: ./run_validation.sh --compare"
