"""Trace a search hit back to a stock library and its asset ID, without calling the library's own API.

Reverse search (Google Vision Web Detection) rarely returns the libraries' own pages, since their previews
carry watermarks; it does return re-hosted copies. A hit is attributed to a stock library in two ways:

* ``page`` — the hit is on the library's own site or CDN (gettyimages.com/detail/…/515612650,
  media.gettyimages.com/id/515612650/…, istockphoto.com/photo/…-gm1122334455-…, vcg.com/creative/1031287654).
* ``file`` — the hit is a re-hosted copy whose file name keeps the library's asset ID
  (…/GettyImages-515612650.jpg, …/istockphoto-1122334455-612x612.jpg, …/VCG41N1234567890.jpg). This only
  counts as evidence once radar.verify has confirmed the copy is the same image as the element.

The result is attached to the match as ``library`` = {"name", "host", "id", "via", "src"}.
"""
import re
from urllib.parse import unquote, urlsplit

GETTY = ("Getty Images", "gettyimages.com")
ISTOCK = ("iStock（Getty 旗下）", "istockphoto.com")
VCG = ("视觉中国", "vcg.com")
SHUTTERSTOCK = ("Shutterstock", "shutterstock.com")
ADOBE = ("Adobe Stock", "stock.adobe.com")

# (host pattern, library, path pattern whose group 1 is the asset ID).
PAGES = [
    (r"media\.gettyimages\.com", GETTY, r"/id/(\d{6,})"),
    (r"(.+\.)?gettyimages\.[a-z.]+", GETTY, r"^/detail/.*?(?<!\d)(\d{6,})/?$"),
    (r"media\.istockphoto\.com", ISTOCK, r"/id/(\d{6,})"),
    (r"(.+\.)?istockphoto\.com", ISTOCK, r"-gm(\d{6,})"),
    (r"(.+\.)?vcg\.com", VCG, r"^/(?:creative|editorial)/(\d{6,})"),
    (r"(.+\.)?fotomore\.com", VCG, r"(VCG\d{2,3}[A-Z]?\d{6,})"),
    (r"(.+\.)?shutterstock\.com", SHUTTERSTOCK, r"^/(?:[a-z-]+/)?image-[a-z]+/.*?-(\d{6,})/?$"),
    (r"stock\.adobe\.com", ADOBE, r"/images/.*?/(\d{6,})/?$"),
]

# File-name patterns that survive re-hosting, matched anywhere in the decoded path. The ID must follow the
# library name directly: a folder such as …/getty-images/2311904.jpg holds the re-seller's own product ID.
FILES = [
    (GETTY, r"getty[\s_-]?images[\s_-]+(\d{6,})"),
    (ISTOCK, r"istock(?:photo)?[\s_-]+(?:gm)?(\d{6,})"),
    (VCG, r"(?<![a-z])(vcg\d{2,3}[a-z]?\d{6,})"),
    (SHUTTERSTOCK, r"shutterstock[\s_-]+(\d{6,})"),
    (ADOBE, r"adobestock[\s_-]+(\d{6,})"),
]


def parts(url):
    try:
        u = urlsplit(url)
        return (u.hostname or "").lower().rstrip("."), unquote(u.path)
    except (TypeError, ValueError):
        return "", ""


def by_page(url):
    host, path = parts(url)
    for host_re, library, pattern in PAGES:
        if re.fullmatch(host_re, host):
            hit = re.search(pattern, path, re.I)
            if hit:
                return library, hit.group(1)
    return None


def by_file(url):
    _, path = parts(url)
    for library, pattern in FILES:
        hit = re.search(pattern, path, re.I)
        if hit:
            return library, hit.group(1)
    return None


def trace(match):
    """Return the stock library a match comes from, or None. Library pages win over file names."""
    urls = [u for u in (match.get("url"), match.get("imageUrl")) if u]
    for via, finder in (("page", by_page), ("file", by_file)):
        for url in urls:
            found = finder(url)
            if found:
                (name, host), asset = found
                return {"name": name, "host": host, "id": asset.upper() if host == VCG[1] else asset, "via": via, "src": url}
    return None


def annotate(matches):
    for m in matches:
        library = trace(m)
        if library:
            m["library"] = library
    return matches
