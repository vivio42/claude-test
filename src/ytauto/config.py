"""設定ファイル(YAML)の読み込みと最小限のバリデーション."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import yaml


class ConfigError(Exception):
    """設定が不正なときに送出される例外."""


@dataclass
class Clip:
    type: str  # "video" | "image"
    path: str
    start: float | None = None
    end: float | None = None
    duration: float | None = None

    def validate(self) -> None:
        if self.type not in ("video", "image"):
            raise ConfigError(f"clip.type は video か image のみ: {self.type!r}")
        if not self.path:
            raise ConfigError("clip.path が空です")
        if self.type == "image" and not self.duration:
            raise ConfigError(f"image クリップには duration が必要です: {self.path}")


@dataclass
class Bgm:
    path: str
    volume: float = 0.15
    fade_out: float = 0.0


@dataclass
class VideoConfig:
    output: str
    width: int
    height: int
    fps: int
    clips: list[Clip]
    bgm: Bgm | None = None
    fade_out: float = 0.0


@dataclass
class YouTubeConfig:
    title: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    category_id: str = "22"
    privacy_status: str = "private"
    publish_at: str | None = None
    made_for_kids: bool = False

    def validate(self) -> None:
        if not self.title:
            raise ConfigError("youtube.title は必須です")
        if len(self.title) > 100:
            raise ConfigError("youtube.title は 100 文字以内にしてください")
        if self.privacy_status not in ("public", "unlisted", "private"):
            raise ConfigError(
                f"privacy_status は public/unlisted/private: {self.privacy_status!r}"
            )
        if self.publish_at and self.privacy_status != "private":
            raise ConfigError(
                "publish_at(予約公開)を使う場合は privacy_status を private にしてください"
            )


@dataclass
class AuthConfig:
    client_secret_file: str = "client_secret.json"
    token_file: str = "token.json"


@dataclass
class Theme:
    """スライドの配色(6 桁 16 進)."""
    bg_top: str = "0d1b2a"
    bg_bottom: str = "1b263b"
    accent: str = "4cc9f0"
    text: str = "e0e1dd"
    muted: str = "9aa5b1"


@dataclass
class GenerateConfig:
    """スライド動画の自動生成に関する設定."""
    topics_file: str = "config/topics.yaml"
    state_file: str = "output/.posted.json"
    brand: str = "IT メモ"
    font: str = ""            # 空なら CJK フォントを自動検出
    font_bold: str = ""       # 空なら font / 自動検出
    theme: Theme = field(default_factory=Theme)
    title_seconds: float = 4.0
    outro_seconds: float = 4.0
    slide_seconds: float = 6.0
    show_date: bool = True
    outro_text: str = "チャンネル登録で毎日1本、IT解説"
    title_suffix: str = ""
    description_footer: str = ""
    default_tags: list[str] = field(default_factory=list)
    selection: str = "date"   # "date"(日付ローテ) | "queue"(未投稿を順に)


@dataclass
class Config:
    video: VideoConfig
    youtube: YouTubeConfig
    auth: AuthConfig
    generate: GenerateConfig | None = None


def _clip_from(raw: dict[str, Any]) -> Clip:
    return Clip(
        type=raw.get("type", "video"),
        path=raw.get("path", ""),
        start=raw.get("start"),
        end=raw.get("end"),
        duration=raw.get("duration"),
    )


def load_config(path: str) -> Config:
    """YAML を読み込み Config を返す. 環境変数 ${VAR} 展開に対応."""
    if not os.path.exists(path):
        raise ConfigError(f"設定ファイルが見つかりません: {path}")

    with open(path, "r", encoding="utf-8") as f:
        raw_text = os.path.expandvars(f.read())
    data = yaml.safe_load(raw_text) or {}

    if "video" not in data:
        raise ConfigError("設定に 'video' セクションがありません")
    if "youtube" not in data:
        raise ConfigError("設定に 'youtube' セクションがありません")

    has_generate = bool(data.get("generate"))

    v = data["video"]
    clips = [_clip_from(c) for c in v.get("clips", [])]
    # generate(自動生成)を使う場合、クリップはスライドから作られるので
    # config 側の video.clips は空でよい。
    if not clips and not has_generate:
        raise ConfigError(
            "video.clips が空です。最低 1 つの素材を指定するか、generate セクションを設定してください"
        )

    bgm = None
    if v.get("bgm") and v["bgm"].get("path"):
        bgm = Bgm(
            path=v["bgm"]["path"],
            volume=float(v["bgm"].get("volume", 0.15)),
            fade_out=float(v["bgm"].get("fade_out", 0.0)),
        )

    video = VideoConfig(
        output=v.get("output", "output/final.mp4"),
        width=int(v.get("width", 1920)),
        height=int(v.get("height", 1080)),
        fps=int(v.get("fps", 30)),
        clips=clips,
        bgm=bgm,
        fade_out=float(v.get("fade_out", 0.0)),
    )

    y = data["youtube"]
    youtube = YouTubeConfig(
        title=y.get("title", ""),
        description=y.get("description", ""),
        tags=list(y.get("tags", [])),
        category_id=str(y.get("category_id", "22")),
        privacy_status=y.get("privacy_status", "private"),
        publish_at=y.get("publish_at"),
        made_for_kids=bool(y.get("made_for_kids", False)),
    )

    a = data.get("auth", {})
    auth = AuthConfig(
        client_secret_file=a.get("client_secret_file", "client_secret.json"),
        token_file=a.get("token_file", "token.json"),
    )

    generate = _generate_from(data.get("generate")) if has_generate else None

    # バリデーション
    for c in clips:
        c.validate()
    youtube.validate()

    return Config(video=video, youtube=youtube, auth=auth, generate=generate)


def _generate_from(raw: dict[str, Any]) -> GenerateConfig:
    """generate セクションを GenerateConfig に変換する."""
    t = raw.get("theme", {}) or {}
    defaults = Theme()
    theme = Theme(
        bg_top=str(t.get("bg_top", defaults.bg_top)),
        bg_bottom=str(t.get("bg_bottom", defaults.bg_bottom)),
        accent=str(t.get("accent", defaults.accent)),
        text=str(t.get("text", defaults.text)),
        muted=str(t.get("muted", defaults.muted)),
    )
    d = GenerateConfig()
    selection = str(raw.get("selection", d.selection))
    if selection not in ("date", "queue"):
        raise ConfigError(f"generate.selection は date か queue: {selection!r}")
    return GenerateConfig(
        topics_file=raw.get("topics_file", d.topics_file),
        state_file=raw.get("state_file", d.state_file),
        brand=raw.get("brand", d.brand),
        font=raw.get("font", d.font),
        font_bold=raw.get("font_bold", d.font_bold),
        theme=theme,
        title_seconds=float(raw.get("title_seconds", d.title_seconds)),
        outro_seconds=float(raw.get("outro_seconds", d.outro_seconds)),
        slide_seconds=float(raw.get("slide_seconds", d.slide_seconds)),
        show_date=bool(raw.get("show_date", d.show_date)),
        outro_text=raw.get("outro_text", d.outro_text),
        title_suffix=raw.get("title_suffix", d.title_suffix),
        description_footer=raw.get("description_footer", d.description_footer),
        default_tags=list(raw.get("default_tags", []) or []),
        selection=selection,
    )
