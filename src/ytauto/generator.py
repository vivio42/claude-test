"""IT ネタから「スライド動画」を自動生成するモジュール.

素材(実写・画像)を用意しなくても、トピック(見出し + 箇条書き)から
タイトル/本文/アウトロのスライドを Pillow で描画し、既存の編集
パイプライン(結合 / BGM / フェード)に流し込んで 1 本の動画に仕上げる。

- テキスト描画は Pillow(独自のフォントラスタライザ)で行うため、
  ffmpeg の drawtext フィルタが無いビルドでも動作する。
- 日本語を含むトピックのため、既定では Noto Sans CJK 等の CJK
  フォントを自動検出する(config で明示指定も可)。
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field

from .config import Clip, GenerateConfig, VideoConfig
from .editor import build_video


class GenerateError(Exception):
    """スライド生成で失敗したときに送出."""


# -------------------------------------------------------------------
# データ構造
# -------------------------------------------------------------------
@dataclass
class Slide:
    heading: str
    bullets: list[str] = field(default_factory=list)


@dataclass
class Topic:
    id: str
    title: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    slides: list[Slide] = field(default_factory=list)


# CJK 対応フォントの探索候補(先に見つかったものを使う)
_FONT_CANDIDATES_REGULAR = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "C:\\Windows\\Fonts\\meiryo.ttc",
    "C:\\Windows\\Fonts\\YuGothM.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
_FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKjp-Bold.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def _first_existing(paths: list[str]) -> str | None:
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def resolve_fonts(gc: GenerateConfig) -> tuple[str, str]:
    """(regular, bold) のフォントパスを解決する.

    config で指定があればそれを最優先し、無ければ CJK 対応フォントを
    自動検出する。どちらも見つからなければ分かりやすいエラーにする。
    """
    regular = gc.font or _first_existing(_FONT_CANDIDATES_REGULAR)
    if not regular:
        raise GenerateError(
            "日本語対応フォントが見つかりません。\n"
            "  - Ubuntu/Debian: sudo apt-get install -y fonts-noto-cjk\n"
            "  - もしくは config の generate.font にフォントファイルのパスを指定してください。"
        )
    bold = gc.font_bold or gc.font or _first_existing(_FONT_CANDIDATES_BOLD) or regular
    return regular, bold


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) != 6:
        raise GenerateError(f"色は 6 桁の 16 進で指定してください: {h!r}")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


# -------------------------------------------------------------------
# 描画ヘルパ
# -------------------------------------------------------------------
def _load_pil():
    try:
        from PIL import Image, ImageDraw, ImageFont  # noqa: F401
    except ImportError as e:  # pragma: no cover
        raise GenerateError(
            "Pillow が未導入です。`pip install -r requirements.txt` を実行してください。"
        ) from e
    return Image, ImageDraw, ImageFont


def _gradient_bg(Image, w: int, h: int, top: tuple, bottom: tuple):
    """上→下の縦方向グラデーション背景を作る."""
    # 1px 幅の縦グラデーションを作って横に引き伸ばす(高速)
    grad = Image.new("RGB", (1, h))
    px = grad.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return grad.resize((w, h))


def _wrap(draw, text: str, font, max_width: int) -> list[str]:
    """max_width(px)に収まるよう改行する.

    半角スペースを含む語は語単位、超過語や日本語は文字単位で折り返す。
    """
    def width(s: str) -> float:
        return draw.textlength(s, font=font)

    lines: list[str] = []
    for paragraph in text.split("\n"):
        if not paragraph:
            lines.append("")
            continue
        line = ""
        # スペース区切りのトークンを基本単位にしつつ、長い語は文字分割
        tokens = paragraph.split(" ")
        for ti, token in enumerate(tokens):
            candidate = token if not line else f"{line} {token}"
            if width(candidate) <= max_width:
                line = candidate
                continue
            # token 単体が入る場合は改行してから置く
            if line:
                lines.append(line)
                line = ""
            if width(token) <= max_width:
                line = token
                continue
            # token 単体が長すぎる(日本語・長い識別子)→ 文字単位で分割
            cur = ""
            for ch in token:
                if width(cur + ch) <= max_width:
                    cur += ch
                else:
                    if cur:
                        lines.append(cur)
                    cur = ch
            line = cur
        lines.append(line)
    return lines


def _draw_kicker_and_footer(
    draw, w: int, h: int, brand: str, accent, muted, font_small
):
    """全スライド共通の上部ブランド帯と下部フッタ."""
    pad = int(w * 0.06)
    # 上部アクセントバー
    draw.rectangle([0, 0, w, int(h * 0.012)], fill=accent)
    # ブランド(kicker)
    draw.text((pad, int(h * 0.05)), brand, font=font_small, fill=accent)
    # 下部フッタライン
    draw.line([(pad, h - int(h * 0.06)), (w - pad, h - int(h * 0.06))], fill=muted, width=2)


# -------------------------------------------------------------------
# スライド生成
# -------------------------------------------------------------------
def render_slides(topic: Topic, gc: GenerateConfig, spec: tuple[int, int], outdir: str,
                  date_label: str = "") -> list[str]:
    """トピックからスライド PNG を生成し、パスのリストを返す."""
    Image, ImageDraw, ImageFont = _load_pil()
    fonts = resolve_fonts(gc)
    reg, bold = fonts
    w, h = spec
    accent = _hex_to_rgb(gc.theme.accent)
    text_c = _hex_to_rgb(gc.theme.text)
    muted = _hex_to_rgb(gc.theme.muted)
    top = _hex_to_rgb(gc.theme.bg_top)
    bottom = _hex_to_rgb(gc.theme.bg_bottom)
    pad = int(w * 0.08)

    f_kicker = ImageFont.truetype(reg, int(h * 0.033))
    paths: list[str] = []
    idx = 0

    def new_canvas():
        img = _gradient_bg(Image, w, h, top, bottom)
        d = ImageDraw.Draw(img)
        _draw_kicker_and_footer(d, w, h, gc.brand, accent, muted, f_kicker)
        return img, d

    def save(img) -> str:
        nonlocal idx
        p = os.path.join(outdir, f"slide_{idx:03d}.png")
        img.save(p)
        paths.append(p)
        idx += 1
        return p

    # ---- タイトルスライド ----
    img, d = new_canvas()
    f_title = ImageFont.truetype(bold, int(h * 0.085))
    f_sub = ImageFont.truetype(reg, int(h * 0.040))
    title_lines = _wrap(d, topic.title, f_title, w - pad * 2)
    line_h = int(h * 0.105)
    block_h = line_h * len(title_lines)
    y = (h - block_h) // 2 - int(h * 0.02)
    for ln in title_lines:
        tw = d.textlength(ln, font=f_title)
        d.text(((w - tw) / 2, y), ln, font=f_title, fill=text_c)
        y += line_h
    # アクセント下線
    uw = int(w * 0.12)
    d.rectangle([(w - uw) // 2, y + int(h * 0.01), (w + uw) // 2, y + int(h * 0.018)], fill=accent)
    if gc.show_date and date_label:
        sw = d.textlength(date_label, font=f_sub)
        d.text(((w - sw) / 2, y + int(h * 0.05)), date_label, font=f_sub, fill=muted)
    save(img)

    # ---- 本文スライド ----
    for si, slide in enumerate(topic.slides, start=1):
        img, d = new_canvas()
        # ページ番号
        pageno = f"{si:02d} / {len(topic.slides):02d}"
        d.text((w - pad - d.textlength(pageno, font=f_kicker), int(h * 0.05)),
               pageno, font=f_kicker, fill=muted)

        # 見出し(フォントは領域に収まるよう軽く縮小)
        head_size = int(h * 0.070)
        f_head = ImageFont.truetype(bold, head_size)
        head_lines = _wrap(d, slide.heading, f_head, w - pad * 2)
        while len(head_lines) > 2 and head_size > int(h * 0.045):
            head_size -= 4
            f_head = ImageFont.truetype(bold, head_size)
            head_lines = _wrap(d, slide.heading, f_head, w - pad * 2)

        y = int(h * 0.16)
        for ln in head_lines:
            d.text((pad, y), ln, font=f_head, fill=text_c)
            y += int(head_size * 1.25)
        # 見出し下のアクセントバー
        d.rectangle([pad, y + int(h * 0.005), pad + int(w * 0.10), y + int(h * 0.013)], fill=accent)
        y += int(h * 0.06)

        # 箇条書き(数に応じてフォントを調整)
        n = max(1, len(slide.bullets))
        body_size = int(h * 0.044) if n <= 4 else int(h * 0.038)
        f_body = ImageFont.truetype(reg, body_size)
        bullet_gap = int(body_size * 0.85)
        marker_col = pad + int(w * 0.015)
        text_col = pad + int(w * 0.055)
        for b in slide.bullets:
            wrapped = _wrap(d, b, f_body, w - text_col - pad)
            # マーカー(アクセントの丸)
            r = int(body_size * 0.16)
            cy = y + int(body_size * 0.5)
            d.ellipse([marker_col - r, cy - r, marker_col + r, cy + r], fill=accent)
            for j, wl in enumerate(wrapped):
                d.text((text_col, y), wl, font=f_body, fill=text_c)
                y += int(body_size * 1.35)
            y += bullet_gap
        save(img)

    # ---- アウトロスライド ----
    img, d = new_canvas()
    f_out = ImageFont.truetype(bold, int(h * 0.060))
    f_thanks = ImageFont.truetype(bold, int(h * 0.075))
    thanks = "ご視聴ありがとうございました"
    tw = d.textlength(thanks, font=f_thanks)
    d.text(((w - tw) / 2, int(h * 0.36)), thanks, font=f_thanks, fill=text_c)
    if gc.outro_text:
        ow = d.textlength(gc.outro_text, font=f_out)
        d.text(((w - ow) / 2, int(h * 0.52)), gc.outro_text, font=f_out, fill=accent)
    save(img)

    return paths


# -------------------------------------------------------------------
# 動画生成(スライド → 既存パイプライン)
# -------------------------------------------------------------------
def build_youtube_meta(topic: Topic, gc: GenerateConfig, base) -> "object":
    """トピック + generate 設定から YouTube メタデータを組み立てて返す.

    base は既存の YouTubeConfig(privacy_status 等の既定値を引き継ぐ)。
    """
    from dataclasses import replace

    title = topic.title + (gc.title_suffix or "")
    if len(title) > 100:
        title = title[:100]
    desc = topic.description or ""
    if gc.description_footer:
        desc = (desc.rstrip() + "\n\n" + gc.description_footer).strip()
    # タグは重複を除いて結合(順序維持)
    tags: list[str] = []
    for t in list(topic.tags) + list(gc.default_tags):
        if t and t not in tags:
            tags.append(t)

    return replace(base, title=title, description=desc, tags=tags)


def generate_video(topic: Topic, vc: VideoConfig, gc: GenerateConfig,
                   date_label: str = "") -> str:
    """トピックからスライド動画を生成し、出力パスを返す."""
    if not topic.slides:
        raise GenerateError(f"トピック {topic.id!r} に slides がありません")

    workdir = tempfile.mkdtemp(prefix="ytgen_",
                               dir=".work" if os.path.isdir(".work") else None)
    print(f"[gen] トピック: {topic.id} / {topic.title}")
    slide_paths = render_slides(topic, gc, (vc.width, vc.height), workdir, date_label)
    print(f"[gen] {len(slide_paths)} 枚のスライドを描画しました")

    # スライドを image クリップとして既存パイプラインへ
    clips: list[Clip] = []
    for i, p in enumerate(slide_paths):
        if i == 0:
            dur = gc.title_seconds
        elif i == len(slide_paths) - 1:
            dur = gc.outro_seconds
        else:
            dur = gc.slide_seconds
        clips.append(Clip(type="image", path=p, duration=float(dur)))

    gen_vc = VideoConfig(
        output=vc.output,
        width=vc.width,
        height=vc.height,
        fps=vc.fps,
        clips=clips,
        bgm=vc.bgm,
        fade_out=vc.fade_out,
    )
    return build_video(gen_vc)
