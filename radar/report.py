"""素材分析报告 PDF 排版。

内容（含权限过滤）由前端按当前身份整理好后传入，这里只负责排版；报告不含操作记录。
中文字体：优先把本机已安装、可嵌入的黑体（只嵌入用到的字）写进 PDF，各阅读器显示一致；
都找不到时退回 reportlab 内置的 CID 字体 STSong-Light（不嵌入，由阅读器提供字形）。
"""
import base64
import io
from xml.sax.saxutils import escape

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont

from reportlab.platypus import (Image as RLImage, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

# (常规, 粗体)；.ttc 需指定子字体序号。只列 TrueType 轮廓的字体，reportlab 不支持嵌入 CFF/OTF。
FONT_CANDIDATES = [
    (("/System/Library/Fonts/STHeiti Light.ttc", 1), ("/System/Library/Fonts/STHeiti Medium.ttc", 1)),  # macOS 华文黑体（简）
    (("C:/Windows/Fonts/msyh.ttc", 0), ("C:/Windows/Fonts/msyhbd.ttc", 0)),  # Windows 微软雅黑
    (("C:/Windows/Fonts/simhei.ttf", 0), None),  # Windows 黑体
    (("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", 0), None),  # Linux 文泉驿微米黑
    (("/Library/Fonts/Arial Unicode.ttf", 0), None),
]


def _register_font():
    for regular, bold in FONT_CANDIDATES:
        try:
            pdfmetrics.registerFont(TTFont("RadarSans", regular[0], subfontIndex=regular[1]))
        except Exception:
            continue
        try:
            pdfmetrics.registerFont(TTFont("RadarSans-Bold", bold[0], subfontIndex=bold[1]) if bold else
                                    TTFont("RadarSans-Bold", regular[0], subfontIndex=regular[1]))
        except Exception:
            pdfmetrics.registerFont(TTFont("RadarSans-Bold", regular[0], subfontIndex=regular[1]))
        pdfmetrics.registerFontFamily("RadarSans", normal="RadarSans", bold="RadarSans-Bold", italic="RadarSans", boldItalic="RadarSans-Bold")
        return "RadarSans"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


FONT = _register_font()

LV = {0: "#2EA121", 1: "#FF8800", 2: "#F54A45"}
GRAY, LINE, SUB, BRAND = "#8F959E", "#DEE0E3", "#646A73", "#3370FF"
MAX_IMAGE_PIXELS = 4000 * 4000


def _style(name, size=9, leading=None, color="#1F2329", **kw):
    return ParagraphStyle(name, fontName=FONT, fontSize=size, leading=leading or size * 1.5, textColor=color,
                          wordWrap="CJK", **kw)


S = {
    "title": _style("title", 18, 26),
    "sub": _style("sub", 9, color=SUB),
    "muted": _style("muted", 8, color=GRAY),
    "body": _style("body", 9),
    "small": _style("small", 8),
    "h2": _style("h2", 12, 18, color=BRAND, spaceBefore=12, spaceAfter=6, keepWithNext=1),
    "h3": _style("h3", 10.5, 15),
    "big": _style("big", 18, 24, alignment=TA_CENTER),
    "center": _style("center", 8, color=SUB, alignment=TA_CENTER),
    "warn": _style("warn", 9, color="#8F4A00"),
}


def t(value):
    return escape(str(value if value is not None else ""))


def br(value):
    return t(value).replace("\n", "<br/>")


def rows_of(items):
    return [(k, br(v)) for k, v in items if isinstance(k, str)]


def p(text, style="body"):
    return Paragraph(text, S[style] if isinstance(style, str) else style)


def lv_tag(lv, label):
    return f'<font color="{LV.get(lv, GRAY)}">■ {t(label)}</font>'


def image(data_url, max_w, max_h):
    """把前端传来的 data URL 解码为图片；无法识别时返回 None（报告仅缺图，不中断导出）。"""
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        return None
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        img = Image.open(io.BytesIO(raw))
        if img.width * img.height > MAX_IMAGE_PIXELS:
            return None
        img = img.convert("RGB")
    except (ValueError, OSError, IndexError):
        return None
    scale = min(max_w / img.width, max_h / img.height)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    out.seek(0)
    return RLImage(out, width=img.width * scale, height=img.height * scale)


def kv(rows, width):
    data = [[p(t(k), "sub"), p(v)] for k, v in rows]
    if not data:
        return Spacer(0, 0)
    tbl = Table(data, colWidths=[36 * mm, width - 36 * mm])
    tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#F0F1F2")),
                             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return tbl


def grid(head, rows, widths, strike=()):
    data = [[p(t(h), "small") for h in head]] + rows
    tbl = Table(data, colWidths=widths, repeatRows=1)
    style = [("FONTNAME", (0, 0), (-1, -1), FONT), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)),
             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F6F7")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    style += [("BACKGROUND", (0, i + 1), (-1, i + 1), colors.HexColor("#FAFAFA")) for i in strike]
    tbl.setStyle(TableStyle(style))
    return tbl


def box(flowables, width, border=LINE, background=None):
    tbl = Table([[flowables]], colWidths=[width])
    style = [("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(border)), ("LEFTPADDING", (0, 0), (-1, -1), 8),
             ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]
    if background:
        style.append(("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(background)))
    tbl.setStyle(TableStyle(style))
    return tbl


def element_block(e, width):
    """单个元素的证据：标题区不拆页，判定与来源表可跨页续排（避免整块挪页留下大片空白）。"""
    head = [p(f'{t(e.get("n"))}. {t(e.get("label"))}　{lv_tag(e.get("lv"), e.get("lvLabel"))}', "h3")]
    if e.get("tags"):
        head.append(p("　".join(f'[{t(x)}]' for x in e["tags"]), "muted"))
    head.append(p(t(e.get("coord", "")), "muted"))
    if e.get("dec"):
        head.append(p(f'法务认定：{t(e["dec"])}', "small"))
    crop = image(e.get("crop"), 22 * mm, 22 * mm)
    top = Table([[crop, head]], colWidths=[25 * mm, width - 25 * mm]) if crop else Table([[head]], colWidths=[width])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("LINEABOVE", (0, 0), (-1, 0), 0.8, colors.HexColor(LINE)), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    lines = [p(f'<font color="{LV.get(it.get("lv"), GRAY)}">●</font> {t(it.get("text"))}　'
               f'<font color="{SUB}">[{t(it.get("kind"))}] [{t(it.get("remedy"))}]</font>') for it in e.get("items", [])]
    lines += [p(f'<font color="{GRAY}">○ {t(note)}</font>', "small") for note in e.get("notes", [])]
    parts = [KeepTogether([top, Spacer(0, 3)] + lines[:1])] + lines[1:]
    matches = e.get("matches", [])
    if matches:
        rows, strike = [], []
        for i, m in enumerate(matches):
            link = f'<a href="{t(m["url"])}" color="{BRAND}">{t(m["url"])}</a>' if m.get("url") else t(m.get("link", ""))
            if m.get("asset"):
                link += f'<br/>图片 ID {t(m["asset"])}'
            rows.append([p(f'{t(m.get("type"))}<br/>{t(m.get("name"))}', "small"), p(t(m.get("mt")), "small"),
                         p(t(m.get("score")), "small"), p(link, "small"),
                         p(f'{t(m.get("eng"))}<br/>{t(m.get("at"))}', "small"), p(t(m.get("note") or "—"), "small")])
            if m.get("dismissed"):
                strike.append(i)
        parts += [Spacer(0, 4), grid(["来源", "匹配类型", "评分", "链接", "检索引擎 / 采集时间", "备注"], rows,
                                     [w * width for w in (.16, .1, .07, .37, .15, .15)], strike)]
    elif e.get("empty"):
        parts.append(p(t(e["empty"]), "muted"))
    return parts


def build_pdf(r):
    buf = io.BytesIO()
    title = f'素材分析报告 · {r.get("file", "")}'
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                            title=title, author="素材版权雷达 AdSource Radar", subject="素材版权风险分析报告")
    width = doc.width
    footer = str(r.get("disclaimer", ""))

    def decorate(canvas, d):
        canvas.saveState()
        canvas.setFont(FONT, 7.5)
        canvas.setFillColor(colors.HexColor(GRAY))
        canvas.drawString(d.leftMargin, 10 * mm, footer)
        canvas.drawRightString(d.leftMargin + d.width, 10 * mm, f"第 {d.page} 页")
        canvas.restoreState()

    story = [p("素材版权风险分析报告", "title"), p(t(r.get("subtitle", "")), "sub"),
             p(f'报告生成：{t(r.get("generated"))} · 导出人：{t(r.get("exporter"))}', "muted"), Spacer(0, 6),
             box([p(f'<b>{t(r.get("disclaimer"))}</b>', "warn"), p(t(r.get("disclaimerSub", "")), "warn")], width, "#FFD8B3", "#FFF3E8")]

    story += [p("一、素材信息", "h2"), kv(rows_of(r.get("info", [])), width)]

    v = r.get("verdict", {})
    verdict = Table([[p(f'<font color="{LV.get(v.get("lv"), SUB)}">{t(v.get("label"))}</font>', "big"),
                      [p(f'<b>{t(v.get("summary"))}</b>'), p(t(v.get("meta", "")), "muted")]]], colWidths=[34 * mm, width - 34 * mm])
    verdict.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(LINE)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story += [p("二、筛查结论", "h2"), verdict, Spacer(0, 4), kv(rows_of(r.get("review", [])), width)]
    for w in r.get("warnings", []):
        story += [Spacer(0, 4), box([p(t(w), "warn")], width, "#FFD8B3", "#FFF3E8")]

    story.append(p("三、风险点清单", "h2"))
    risks = r.get("risks", [])
    if risks:
        rows = [[p(t(x.get("n")), "small"), p(t(x.get("el")), "small"), p(t(x.get("kind")), "small"),
                 p(lv_tag(x.get("lv"), x.get("label")), "small"), p(t(x.get("text")), "small"),
                 p(t(x.get("remedy")), "small"), p(t(x.get("dec")), "small")] for x in risks]
        story.append(grid(["#", "涉及元素", "风险类型", "等级", "风险原因", "建议处理", "法务认定"], rows,
                          [w * width for w in (.05, .11, .1, .1, .42, .12, .1)]))
    else:
        story.append(p(t(r.get("risksEmpty", "")), "muted"))

    story.append(p("四、元素拆分", "h2"))
    fig = image(r.get("figure"), width * .75, 120 * mm)
    if fig:
        story += [fig, p(f'编号对应下方元素　<font color="{LV[2]}">■</font> 高风险　<font color="{LV[1]}">■</font> 中风险　'
                         f'<font color="{GRAY}">□</font> 未发现风险', "center"), Spacer(0, 6)]
    else:
        story.append(p("素材图片无法嵌入报告，以下仅列出元素与证据。", "muted"))
    rows = [[p(t(e.get("n")), "small"), p(t(e.get("label")), "small"), p(lv_tag(e.get("lv"), e.get("lvLabel")), "small"),
             p(t(e.get("kinds") or "—"), "small"), p(t(e.get("sources")), "small"), p(t(e.get("decShort") or "—"), "small")]
            for e in r.get("elements", [])]
    story.append(grid(["#", "元素", "预筛等级", "风险类型", "疑似来源数", "法务认定"], rows, [w * width for w in (.06, .18, .16, .26, .14, .2)]))

    story.append(p("五、逐元素证据", "h2"))
    for e in r.get("elements", []):
        story += element_block(e, width) + [Spacer(0, 10)]

    story.append(p("六、元信息线索", "h2"))
    meta = r.get("meta", [])
    if meta:
        story.append(kv([(m.get("k"), t(m.get("v")) + (f'　<font color="{LV.get(m.get("lv"), GRAY)}">[{t(m["flag"])}]</font>' if m.get("flag") else ""))
                         for m in meta], width))
    else:
        story.append(p("当前提取范围内未发现版权线索", "muted"))

    story += [Spacer(0, 14), KeepTogether([p(t(r.get("disclaimer", "")), "muted"), p(t(r.get("footer", "")), "muted")])]
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buf.getvalue()
