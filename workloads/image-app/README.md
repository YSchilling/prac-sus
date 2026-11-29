# Gallery image processing workload

A batch worker processes JPEG uploads into 160 × 160 center-cropped thumbnails
and aspect-preserving previews with a 960-pixel longest edge. It exercises
JPEG decoding, resampling, encoding and filesystem reads and writes. Each
run generates its own seeded portrait and landscape images before the first
phase marker. The full profile uses 24 synthetic 2400 × 1600 or 1600 × 2400
uploads. Inputs and outputs fit in the page cache. Writes use ordinary
buffered I/O, so encoded bytes report application output, not disk traffic.

| Full profile phase | Duration | Work |
| --- | ---: | --- |
| idle | 60 s | Post-preparation idle |
| thumbnail-1 | 90 s | One worker creates square thumbnails |
| gallery-1 | 90 s | One worker creates both renditions |
| gallery-4 | 90 s | Four workers create the same two renditions |
| idle | 60 s | Post-processing idle |
| verify | Until complete | Decode every final output, check dimensions and inventory, log digest |

Each active phase repeatedly processes its corpus for the specified duration
and finishes any upload in progress. Workers own disjoint input shards and
replace their own outputs on subsequent passes to bound disk use. JSON log
lines report completed uploads, achieved uploads/s and cumulative encoded
bytes. UTC markers identify phase boundaries for the existing window parser.
Allow about seven minutes plus image pull and scheduling per full run.

## Local smoke run

From the repository root, use a **new** run directory. The smoke profile uses
eight smaller images, two-second active phases and one-second idle phases.

```sh
run_dir=$(mktemp -d "$HOME/tmp/image-app.XXXXXX")
uv run --no-project --with Pillow==12.0.0 python workloads/image-app/app.py \
  "$run_dir/data" --profile smoke --seed 42 > "$run_dir/r1-image-app.log"
python3 tools/lab_windows.py --node sut-01 "$run_dir/r1-image-app.log"
```

The application exits nonzero on a processing or verification failure. A
successful log ends with a UTC `done` marker. Smoke windows check integration;
use full-length phases for 10-second power samples.

## Lab run

From the repository root on a build host with access to the lab registry:

```sh
docker build -t registry.lab:5010/prac-sus/image-app:v1 workloads/image-app
docker push registry.lab:5010/prac-sus/image-app:v1
```

On the lab control node, from the checkout, run one pilot:

```sh
bash tools/lab_repeat.sh --perf 1 workloads/image-app.yaml
```

The Job selects the SUT and writes to a disk-backed `emptyDir`. The exported
log and Prometheus snapshot survive Job removal. Check the image digest and
use a fresh registry tag when changing the application. If reserving this
application for final evaluation, assign `job=image-app` the `locked` role in
the snapshot registry before selecting training data. The fetch tool
automatically does this only for `mixed`.
