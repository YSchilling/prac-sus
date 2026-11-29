"""Generate a repeatable upload corpus and exercise a gallery's image pipeline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import random
import time

from PIL import Image, ImageDraw, ImageOps


def mark(name):
    print(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), name, flush=True)


def prepare(directory, count, size, seed):
    rng = random.Random(seed)
    paths = []
    for number in range(count):
        # Alternate landscape and portrait. Upscaled coarse texture and sharp
        # shapes give the encoder reproducible detail at two spatial scales.
        width, height = size if number % 2 == 0 else size[::-1]
        tile = (width // 8, height // 8)
        texture = Image.frombytes("RGB", tile, rng.randbytes(tile[0] * tile[1] * 3))
        photo = texture.resize((width, height), Image.Resampling.BICUBIC)
        draw = ImageDraw.Draw(photo)
        for _ in range(24):
            x, y = rng.randrange(width), rng.randrange(height)
            draw.ellipse((x, y, x + width // 8, y + height // 8),
                         fill=tuple(rng.randrange(256) for _ in range(3)))
        path = directory / f"upload-{number:03d}.jpg"
        photo.save(path, quality=88)
        paths.append(path)
    return paths


def render(source, output, gallery):
    """Publish one square thumbnail and, for gallery jobs, a scaled preview."""
    thumbnail = output / (source.stem + "-thumb.jpg")
    with Image.open(source) as photo:
        thumb = ImageOps.fit(photo, (160, 160), method=Image.Resampling.LANCZOS)
        thumb.save(thumbnail, quality=80)
        written = thumbnail.stat().st_size
        if gallery:
            photo.thumbnail((960, 960), Image.Resampling.LANCZOS)
            preview = output / (source.stem + "-preview.jpg")
            photo.save(preview, quality=85)
            written += preview.stat().st_size
    return written


def run_phase(name, sources, output, workers, seconds, gallery):
    # Disjoint input shards ensure that each output has exactly one writer.
    def process(shard):
        count = written = 0
        while time.monotonic() < deadline:
            source = shard[count % len(shard)]
            written += render(source, output, gallery)
            count += 1
        return count, written

    mark(name + " start")
    start = time.monotonic()
    deadline = start + seconds
    with ThreadPoolExecutor(max_workers=workers) as pool:
        stats = list(pool.map(process, [sources[i::workers] for i in range(workers)]))
    elapsed = time.monotonic() - start
    count = sum(n for n, _ in stats)
    if any(n == 0 for n, _ in stats):
        raise RuntimeError(f"worker completed no uploads in {name}")
    print(json.dumps(dict(phase=name, workers=workers, seconds=round(elapsed, 3),
                          uploads=count, uploads_per_second=round(count / elapsed, 2),
                          encoded_bytes=sum(size for _, size in stats))), flush=True)
    return stats


def verify(sources, output, workers, stats, gallery):
    # For short smoke runs a worker may have processed only part of its shard.
    expected = {}
    for i, (count, _) in enumerate(stats):
        for source in sources[i::workers][:count]:
            expected[source.stem + "-thumb.jpg"] = (160, 160)
            if gallery:
                with Image.open(source) as photo:
                    photo.thumbnail((960, 960))
                    expected[source.stem + "-preview.jpg"] = photo.size
    if {path.name for path in output.iterdir()} != set(expected):
        raise ValueError(f"unexpected output inventory in {output}")
    digest = sha256()
    for name, size in sorted(expected.items()):
        path = output / name
        with Image.open(path) as image:
            image.load()
            if image.format != "JPEG" or image.size != size:
                raise ValueError(f"invalid rendition: {path}")
        digest.update(sha256(path.read_bytes()).digest())
    print(json.dumps(dict(verified=len(expected), phase=output.name,
                          sha256=digest.hexdigest())), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new run directory")
    parser.add_argument("--profile", choices=("full", "smoke"), default="full")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    full = args.profile == "full"
    args.directory.mkdir(parents=True, exist_ok=False)
    sources = prepare(args.directory, 24 if full else 8,
                      (2400, 1600) if full else (1200, 800), args.seed)
    print(json.dumps(dict(profile=args.profile, seed=args.seed, sources=len(sources))), flush=True)
    idle, duration = (60, 90) if full else (1, 2)
    mark("idle start")
    time.sleep(idle)
    results = []
    for name, workers, gallery in (("thumbnail-1", 1, False), ("gallery-1", 1, True),
                                   ("gallery-4", 4, True)):
        output = args.directory / name
        output.mkdir()
        stats = run_phase(name, sources, output, workers, duration, gallery)
        results.append((output, workers, stats, gallery))
    mark("idle start")
    time.sleep(idle)
    mark("verify start")
    for output, workers, stats, gallery in results:
        verify(sources, output, workers, stats, gallery)
    mark("done")


if __name__ == "__main__":
    main()
