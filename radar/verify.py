"""Download reverse-search candidates and verify them against the element with ORB + pHash.

Google Vision only labels a hit as full / partial / similar; it gives no similarity value. Here the
candidate image is fetched and compared locally:

* ORB keypoints + ratio test + RANSAC homography: how many keypoints of the element land consistently on
  the candidate (``orb`` = inlier count). This survives cropping, scaling and small rotations.
* pHash: the candidate is warped back into the element's frame with that homography and hashed, so a
  cropped element is compared with the matching region rather than the whole candidate (``ph`` = Hamming
  distance out of 64).
"""
import io
import ipaddress
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = np = None

FETCH_LIMIT = threading.BoundedSemaphore(16)
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 24_000_000
FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}
EDGE = 800          # both images are compared at this long edge
MIN_GOOD = 8        # ratio-test matches needed before fitting a homography
ORB_FULL = 40       # inliers at which ORB evidence counts in full
COVER_FULL = 0.3    # share of the element the inliers must span (convex hull) to count in full
VERIFIED = 85       # compare score at which a located candidate counts as the same image (= rule v3 high line)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


def available():
    return cv2 is not None


def public(url):
    """Only fetch http(s) URLs whose host resolves exclusively to public addresses."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(routable(ipaddress.ip_address(info[4][0].split("%")[0])) for info in infos)


# Proxy tools in fake-IP mode (Clash, Surge…) resolve every host into the benchmarking ranges
# (RFC 2544 for IPv4, RFC 5180 for IPv6); no real internal service lives there.
FAKE_IP = (ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("2001:2::/48"))


def routable(ip):
    return ip.is_global or any(ip.version == net.version and ip in net for net in FAKE_IP)


class CheckedRedirect(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public(newurl):
            raise ValueError("redirect to a non-public address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = build_opener(CheckedRedirect)


@lru_cache(maxsize=256)
def fetch(url):
    """Candidate image, at most EDGE*2 on the long edge. Raises on any failure (failures are not cached)."""
    if not public(url):
        raise ValueError("non-public URL")
    with FETCH_LIMIT:
        with OPENER.open(Request(url, headers={"User-Agent": UA, "Accept": "image/*"}), timeout=3) as response:
            data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("candidate too large")
    with Image.open(io.BytesIO(data)) as im:
        if im.format not in FORMATS or im.width * im.height > MAX_PIXELS:
            raise ValueError("unsupported candidate")
        im.draft("RGB", (EDGE * 2, EDGE * 2))
        image = (im.convert("RGBA") if im.mode == "P" else im).convert("RGB")
    image.thumbnail((EDGE * 2, EDGE * 2))
    return image


def gray(image):
    """Grayscale array scaled so the long edge is EDGE (small crops are enlarged at most 3x)."""
    factor = min(EDGE / max(image.size), 3)
    size = (max(1, round(image.width * factor)), max(1, round(image.height * factor)))
    return cv2.cvtColor(np.asarray(image.resize(size, Image.Resampling.LANCZOS)), cv2.COLOR_RGB2GRAY)


def phash(array):
    from radar.analysis import perceptual_hash
    return perceptual_hash(Image.fromarray(array))


def sane(H, w, h, cw, ch):
    """The element's corners must map to a convex, non-degenerate quad that mostly lies on the candidate."""
    if H is None or not np.isfinite(H).all():
        return False
    quad = cv2.perspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2), H).reshape(-1, 2)
    if not cv2.isContourConvex(quad.astype(np.float32)):
        return False
    area = cv2.contourArea(quad)
    if area < 0.01 * cw * ch or area > 4 * cw * ch:
        return False
    x, y = quad[:, 0].clip(0, cw), quad[:, 1].clip(0, ch)
    inside = cv2.contourArea(np.stack([x, y], 1).astype(np.float32))
    return inside >= 0.6 * area


def compare(element, candidate):
    """ORB inliers and region pHash distance between an element crop and a candidate image."""
    a, b = gray(element), gray(candidate)
    orb = cv2.ORB_create(nfeatures=2000)
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    inliers, coverage, region = 0, 0.0, None
    if da is not None and db is not None and len(ka) >= MIN_GOOD and len(kb) >= MIN_GOOD:
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
        good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
        if len(good) >= MIN_GOOD:
            src = np.float32([ka[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
            dst = np.float32([kb[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
            H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
            if mask is not None and sane(H, a.shape[1], a.shape[0], b.shape[1], b.shape[0]):
                inliers = int(mask.sum())
                points = src[mask.ravel() == 1].reshape(-1, 2)
                coverage = cv2.contourArea(cv2.convexHull(points)) / (a.shape[0] * a.shape[1])
                region = cv2.warpPerspective(b, np.linalg.inv(H), (a.shape[1], a.shape[0]), flags=cv2.INTER_LINEAR)
    target = region if region is not None else b
    return inliers, bin(phash(a) ^ phash(target)).count("1"), region is not None, round(coverage, 3)


def score(inliers, distance, located, coverage):
    """0-100 similarity. 0.6·pHash + 0.4·ORB (the CLIP-free part of the planned 0.5/0.3/0.2 formula).

    * pHash similarity is scaled so a random pair (distance ≈ 32) gives 0 and an identical region gives 1.
    * ORB evidence needs both enough RANSAC inliers and inliers spread over the element (convex-hull
      coverage): a shared vendor watermark alone yields many inliers packed into a small corner.
    * Widespread geometric agreement is decisive on its own (up to 95), since re-compression, overlays or a
      different preview rendition can push the pHash distance up while the keypoints still line up.
    * Without a geometric match the pHash half is capped, so whole-image look-alikes stay low.
    """
    ph = max(0.0, min(1.0, (32 - distance) / 24))
    orb = min(inliers / ORB_FULL, 1.0) * min(coverage / COVER_FULL, 1.0)
    if not located:
        return round(100 * 0.6 * ph * 0.5)
    return round(100 * max(0.6 * ph + 0.4 * orb, 0.95 * orb))


# Stock-library candidates are compared first: they are the evidence that decides the risk level. Matched
# anywhere in the URL, since re-hosted copies often keep the library name in the file name
# (…/shutterstock_2757536529.webp).
STOCK_HINTS = ("shutterstock", "gettyimages", "istock", "vcg.com", "cfp.cn", "stock.adobe", "adobestock", "alamy",
               "dreamstime", "123rf", "depositphotos", "quanjing", "hellorf", "veer.com")


def stock_first(m):
    if m.get("library"):
        return 0
    text = " ".join(m.get(k) or "" for k in ("url", "imageUrl")).lower()
    return 0 if any(h in text for h in STOCK_HINTS) else 1


def verify(element, matches, strong=12):
    """Fetch candidates and attach orb / ph / cmpScore / verified. Returns seconds spent (summed over threads).

    Full / partial matches are checked (up to ``strong``, stock libraries first), since those decide the risk
    level. "Similar image" hits are not downloaded: on the calibration set none of them was the same image,
    and fetching them roughly doubled the search time. The exception is a hit traced to a stock library
    (radar.stock): a watermarked library preview is often only rated "similar", and there are few of them.
    """
    if not available():
        return 0.0
    start = time.monotonic()
    usable = sorted((m for m in matches if m.get("imageUrl")), key=stock_first)
    picked = [m for m in usable if m["mt"] != "相似图" or m.get("library")][:strong]

    def one(m):
        try:
            inliers, distance, located, coverage = compare(element, fetch(m["imageUrl"]))
        except Exception:
            m["cmpError"] = "候选图未能下载或解码，保留检索参考分"
            return
        s = score(inliers, distance, located, coverage)
        m.update(orb=inliers, ph=distance, cover=coverage, cmpScore=s, verified=located and s >= VERIFIED)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(one, picked))
    matches.sort(key=lambda m: -(m["cmpScore"] if "cmpScore" in m else m.get("fallbackScore", 0)))
    return time.monotonic() - start

