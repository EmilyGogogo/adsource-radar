"""Short-video screening: pick one keyframe per shot and reuse the image scan on each.

The keyframes are laid out on one contact sheet, which becomes the material's image. Every element box is
translated into sheet coordinates, so the detail page, manual re-search and the PDF report work unchanged.
"""
import io
import math
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw

from radar.analysis import RESAMPLE, cv2, np, scan

MAX_SECONDS = 60
MAX_FRAMES = 8
STEP = 0.5          # sampling interval in seconds
# Shot cuts: colour histograms (HSV, Bhattacharyya distance) barely move during pans and zooms, while dHash
# does, so a cut needs a clear histogram change; a weaker one counts when the layout (dHash) changes too.
CUT_HIST, SOFT_HIST, SOFT_HASH = 0.35, 0.2, 20
LONGEST = 5.0       # a single take longer than this contributes one keyframe per LONGEST seconds
SAME_HIST, SAME_HASH = 0.12, 10  # a keyframe this close to an earlier one is a repeated shot
CELL = 960          # long edge of a keyframe on the sheet; scans run at this size
GAP, LABEL = 16, 44
FRAME_SCANS = 2     # keyframes scanned at once; each scan already searches its elements in parallel


def is_video(data):
    """MP4 / MOV (ISO base media) files carry an ``ftyp`` box right after the first size field."""
    return len(data) > 12 and data[4:8] == b"ftyp"


def stamp(t):
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


def dhash(frame):
    small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (9, 8), interpolation=cv2.INTER_AREA)
    return int("".join("1" if b else "0" for b in (small[:, 1:] > small[:, :-1]).flatten()), 2)


def distance(a, b):
    return bin(a ^ b).count("1")


def histogram(frame):
    h = cv2.calcHist([cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)], [0, 1], None, [16, 8], [0, 180, 0, 256])
    return cv2.normalize(h, h).flatten()


def apart(a, b):
    """``(histogram distance, dHash distance)`` between two samples ``(index, hash, histogram)``."""
    return cv2.compareHist(a[2], b[2], cv2.HISTCMP_BHATTACHARYYA), distance(a[1], b[1])


def _open(path):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise ValueError("无法解码视频，请使用 H.264 编码的 MP4 / MOV")
    return cap


def keyframes(path):
    """``(info, [(seconds, PIL image)])``: one representative frame per shot, at most ``MAX_FRAMES``."""
    if cv2 is None:
        raise ValueError("视频筛查需要 OpenCV")
    cap = _open(path)
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if count <= 0 or not w or not h:
            raise ValueError("无法读取视频时长或分辨率")
        seconds = count / fps
        if seconds > MAX_SECONDS + 0.5:
            raise ValueError(f"视频时长 {seconds:.0f} 秒，目前仅支持 {MAX_SECONDS} 秒以内的短视频")
        every = max(1, round(fps * STEP))
        # Pass 1: hash a sample every STEP seconds (grab() skips decoding the frames in between where it can).
        samples, index = [], 0
        while True:
            if index % every == 0:
                ok, frame = cap.read()
                if not ok:
                    break
                samples.append((index, dhash(frame), histogram(frame)))
            elif not cap.grab():
                break
            index += 1
    finally:
        cap.release()
    if not samples:
        raise ValueError("视频中没有可读取的画面")

    shots, longest = [[samples[0]]], max(1, round(LONGEST / STEP))
    for s in samples[1:]:
        shot = shots[-1]
        hist, bits = apart(s, shot[-1])
        if hist > CUT_HIST or (hist > SOFT_HIST and bits > SOFT_HASH) or len(shot) >= longest:
            shots.append([s])
        else:
            shot.append(s)
    picks = []
    for shot in sorted(shots, key=len, reverse=True):  # longer shots first when there are too many
        middle = shot[len(shot) // 2]
        if all(apart(middle, p)[0] > SAME_HIST or apart(middle, p)[1] > SAME_HASH for p in picks):
            picks.append(middle)
        if len(picks) == MAX_FRAMES:
            break
    wanted = sorted(p[0] for p in picks)

    # Pass 2: decode just the chosen frames, reading sequentially (seeking is unreliable in many MP4s).
    frames, cap, index = [], _open(path), 0
    try:
        for target in wanted:
            while index < target:
                if not cap.grab():
                    break
                index += 1
            ok, frame = cap.read()
            index += 1
            if ok:
                image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                image.thumbnail((CELL, CELL), RESAMPLE)
                frames.append((target / fps, image))
    finally:
        cap.release()
    if not frames:
        raise ValueError("视频中没有可读取的画面")
    info = {"seconds": round(seconds, 2), "fps": round(fps, 2), "width": w, "height": h, "shots": len(shots)}
    return info, frames


def sheet(frames):
    """Lay keyframes out left to right (max 4 per row), each under a time label. Returns the sheet and cell boxes."""
    cols = min(len(frames), 4)
    rows = math.ceil(len(frames) / cols)
    cw, ch = max(f.width for _, f in frames), max(f.height for _, f in frames)
    out = Image.new("RGB", (cols * cw + (cols + 1) * GAP, rows * (ch + LABEL) + (rows + 1) * GAP), "#F2F3F5")
    draw = ImageDraw.Draw(out)
    boxes = []
    for i, (t, frame) in enumerate(frames):
        x = GAP + (i % cols) * (cw + GAP)
        y = GAP + (i // cols) * (ch + LABEL + GAP)
        draw.text((x + 4, y + 8), f"#{i + 1}  {stamp(t)}", fill="#1F2329", font_size=26)
        out.paste(frame, (x, y + LABEL))
        boxes.append([x, y + LABEL, frame.width, frame.height])
    return out, boxes


def prepare(data):
    """Decode an uploaded video into ``(sheet image, layout)``; ``layout`` is stored next to the upload."""
    fd, path = tempfile.mkstemp(suffix=".mp4")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        info, frames = keyframes(path)
    finally:
        os.unlink(path)
    image, boxes = sheet(frames)
    layout = {**info, "bytes": len(data), "frames": [{"t": round(t, 2), "box": b} for (t, _), b in zip(frames, boxes)]}
    return image, layout


def in_frame(image, layout, bbox, foreground):
    """Re-search on a video: the keyframe holding ``bbox``, with the boxes moved into that frame's coordinates."""
    cx, cy = bbox[0] + bbox[2] / 2, bbox[1] + bbox[3] / 2
    fx, fy, fw, fh = next((f["box"] for f in layout["frames"]
                           if f["box"][0] <= cx < f["box"][0] + f["box"][2] and f["box"][1] <= cy < f["box"][1] + f["box"][3]),
                          layout["frames"][0]["box"])

    def local(b):
        x1, y1 = max(b[0] - fx, 0), max(b[1] - fy, 0)
        x2, y2 = min(b[0] + b[2] - fx, fw), min(b[1] + b[3] - fy, fh)
        return [x1, y1, x2 - x1, y2 - y1] if x2 - x1 >= 4 and y2 - y1 >= 4 else None

    inside = [b for b in map(local, foreground) if b]
    return image.crop((fx, fy, fx + fw, fy + fh)), local(bbox) or [0, 0, fw, fh], inside


def jpeg_bytes(image):
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=92)
    return out.getvalue()


def scan_video(image, layout, engines, folder, progress=lambda stage, done=0, total=0: None):
    """Scan every keyframe cell of the sheet and merge the results in sheet coordinates."""
    start = time.monotonic()
    frames = layout["frames"]
    progress("正在筛查关键帧", 0, len(frames))
    done = {"n": 0}

    def one(i):
        f = frames[i]
        x, y, w, h = f["box"]
        cell = image.crop((x, y, x + w, y + h))
        # No split timeout for keyframes: a video is not screened interactively, so waiting for the full
        # semantic split beats falling back to coarse Google Vision boxes.
        result = scan(jpeg_bytes(cell), cell, engines, folder, split_timeout=None)
        done["n"] += 1
        progress("正在筛查关键帧", done["n"], len(frames))
        return result

    with ThreadPoolExecutor(max_workers=FRAME_SCANS) as pool:
        results = list(pool.map(one, range(len(frames))))

    elements, engines_used, origin = [], [], {}
    timing = {"split": 0, "search": 0, "cmp": 0}
    for i, (f, r) in enumerate(zip(frames, results)):
        x0, y0 = f["box"][:2]
        tag = f"关键帧 #{i + 1} · {stamp(f['t'])}"
        for e in r["elements"]:
            x, y, w, h = e["bbox"]
            e = {**e, "bbox": [x + x0, y + y0, w, h], "frame": i, "t": f["t"]}
            e["note"] = tag + (" · " + e["note"] if e.get("note") else "")
            elements.append(e)
        for w in r["warnings"]:
            origin.setdefault(w, []).append(i)
        engines_used += [e for e in r["engines"] if e not in engines_used]
        # Frames run concurrently, so a per-stage sum would exceed the wall clock: report the slowest frame.
        for k in timing:
            timing[k] = max(timing[k], r["time"][k])
    warnings = [w if len(ids) == len(frames) else f"{w}（关键帧 {'、'.join(f'#{i + 1}' for i in ids)}）"
                for w, ids in origin.items()]
    warnings.append("视频仅筛查画面关键帧，未检测音频 / 背景音乐，配乐授权需人工核实。")
    times = "、".join(stamp(f["t"]) for f in frames)
    meta = [
        ["文件格式", f"视频 · {layout['width']}×{layout['height']} · {layout['seconds']:.1f} 秒 · "
                     f"{layout['fps']:g} fps · {layout['bytes'] // 1024} KB", "info"],
        ["关键帧", f"{len(frames)} 帧（共识别 {layout['shots']} 个镜头）：{times}；元素框标在对应关键帧上", "info"],
    ]
    return {"meta": meta, "elements": elements, "warnings": warnings, "engines": engines_used,
            "video": {k: layout[k] for k in ("seconds", "fps", "width", "height", "shots", "frames")},
            "time": {**{k: round(v, 2) for k, v in timing.items()}, "total": round(time.monotonic() - start, 2)}}
