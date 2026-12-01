"""Official stock-library search slots (reserved, not yet connected).

Each provider takes an element crop (PIL image) and returns matches in the same shape as Google Vision's:
``{"url", "imageUrl", "mt", "fallbackScore", "eng", "specific", "evidenceAt"}`` plus ``asset`` (the library's
asset ID). ``imageUrl`` should be the library's preview/thumbnail so radar.verify can confirm the hit with
ORB + pHash; ``url`` should be the asset detail page used as evidence.

A provider is listed as configured once its credentials are present in the environment, and only runs for
a client whose engine list includes its key (data-compliance settings in the web UI). Until the request
code below is filled in against the vendor's documentation, a configured provider reports
「接口已预留，待对接」 instead of silently returning nothing.
"""
import os
import time


class NotConnected(Exception):
    """Credentials present but the vendor request has not been implemented yet."""


def env(*names):
    values = [os.getenv(n, "").strip() for n in names]
    return values if all(values) else None


def hit(url, image_url, asset, eng, mt="局部匹配", score=80):
    return {"url": url, "imageUrl": image_url, "asset": asset, "mt": mt, "fallbackScore": score, "eng": eng,
            "specific": True, "evidenceAt": round(time.time() * 1000)}


def vcg_search(image):
    """视觉中国官方以图搜图。

    TODO（拿到视觉中国企业接口后）：
      1. 按视觉中国提供的接口文档完成鉴权（预留环境变量 VCG_API_KEY / VCG_API_SECRET，可按实际增减）。
      2. 上传 ``image``（建议 JPEG，长边 ≤1600px），取回相似结果列表。
      3. 每条结果返回 hit(url=资产详情页 https://www.vcg.com/creative/<id>, image_url=预览图, asset=VCG 资产 ID,
         eng=ENGINE_NAMES["vcg"])；接口若给出完全/局部匹配区分，映射到 mt="完全匹配"/"局部匹配"。
    """
    if not env("VCG_API_KEY", "VCG_API_SECRET"):
        raise NotConnected("视觉中国接口未配置")
    raise NotConnected("视觉中国官方检索接口已预留，待按官方文档对接")


def getty_search(image):
    """Getty Images 官方以图搜图（Getty API v3 的 search-by-image）。

    TODO（拿到 Getty API Key 后，以 Getty 开发者文档为准）：
      1. 鉴权：预留环境变量 GETTY_API_KEY / GETTY_API_SECRET（Api-Key 请求头 + OAuth client credentials）。
      2. 上传 ``image`` 获得临时图片地址，再用该地址检索 creative 与 editorial 图片。
      3. 每条结果返回 hit(url=gettyimages.com 详情页, image_url=缩略图, asset=Getty 资产 ID,
         eng=ENGINE_NAMES["getty"])；iStock 来源的资产同样指向 gettyimages.com 详情页。
    """
    if not env("GETTY_API_KEY", "GETTY_API_SECRET"):
        raise NotConnected("Getty 接口未配置")
    raise NotConnected("Getty 官方检索接口已预留，待按官方文档对接")


PROVIDERS = {
    "vcg": (vcg_search, ("VCG_API_KEY", "VCG_API_SECRET")),
    "getty": (getty_search, ("GETTY_API_KEY", "GETTY_API_SECRET")),
}
ENGINE_NAMES = {"vcg": "视觉中国官方检索", "getty": "Getty Images 官方检索"}
DOMESTIC = {"vcg"}  # 境内服务，可用于「未发布素材不得出境」的使用方


def configured():
    return {key: bool(env(*names)) for key, (_, names) in PROVIDERS.items()}


def search(image, engines):
    """Run every configured, client-enabled provider. Returns (matches, notes)."""
    matches, notes = [], []
    ready = configured()
    for key, (provider, _) in PROVIDERS.items():
        if key not in engines or not ready[key]:
            continue
        try:
            matches.extend(provider(image))
        except NotConnected as exc:
            notes.append(str(exc))
        except Exception:
            notes.append(f"{ENGINE_NAMES[key]}检索失败，可重新检索。")
    return matches, notes
