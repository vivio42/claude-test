"""CLI: 生成 → 編集 → アップロードのオーケストレーション.

素材を自分で用意して編集する使い方:
    python -m ytauto.cli build   --config config/config.yaml   # 編集のみ
    python -m ytauto.cli upload  --config config/config.yaml   # 既存動画をアップロードのみ
    python -m ytauto.cli run     --config config/config.yaml   # 編集してアップロード

IT ネタからスライド動画を自動生成する使い方(1 日 1 投稿向け):
    python -m ytauto.cli gen     --config config/config.yaml   # 生成のみ(アップロードしない)
    python -m ytauto.cli daily   --config config/config.yaml   # 生成してアップロード
    python -m ytauto.cli topics  --config config/config.yaml   # トピック一覧/投稿予定を表示

認可:
    python -m ytauto.cli auth    --config config/config.yaml   # token.json 生成のみ
"""

from __future__ import annotations

import argparse
import datetime as _dt
import sys

from .config import ConfigError, load_config
from .editor import EditorError, build_video
from .uploader import UploadError, upload_video


def _cmd_build(cfg, args) -> int:
    build_video(cfg.video)
    return 0


def _cmd_upload(cfg, args) -> int:
    vid = upload_video(cfg.video.output, cfg.youtube, cfg.auth)
    print(f"videoId={vid}")
    return 0


def _cmd_run(cfg, args) -> int:
    build_video(cfg.video)
    vid = upload_video(cfg.video.output, cfg.youtube, cfg.auth)
    print(f"videoId={vid}")
    return 0


def _cmd_auth(cfg, args) -> int:
    # 認可フローを走らせて token.json を用意する(アップロードはしない)
    from .uploader import _build_service

    _build_service(cfg.auth)
    print("[auth] 認可完了。token.json を保存しました。")
    return 0


def _date_label(d: _dt.date | None = None) -> str:
    d = d or _dt.date.today()
    return f"{d.year}年{d.month}月{d.day}日"


def _resolve_config_path(path: str) -> str:
    """指定の config が無ければ *.example.yaml にフォールバックする.

    こうしておくと、ユーザー個別の config.yaml を作らなくても
    example のまま(CI やお試しで)すぐ動く。
    """
    import os

    if os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    example = f"{root}.example{ext}"
    if os.path.exists(example):
        print(f"[info] {path} が無いため {example} を使用します。", file=sys.stderr)
        return example
    return path  # 存在しないまま渡す(load_config が分かりやすいエラーを出す)


def _select_topic(cfg, args):
    """config の generate 設定に従って今日のトピックを 1 件選ぶ."""
    from .topics import load_state, load_topics, pick_topic

    gc = cfg.generate
    topics = load_topics(gc.topics_file)
    state = load_state(gc.state_file)
    return topics, state, pick_topic(
        topics, strategy=gc.selection, state=state, topic_id=getattr(args, "topic", None)
    )


def _cmd_gen(cfg, args) -> int:
    if not cfg.generate:
        raise ConfigError("config に generate セクションがありません(自動生成に必要)")
    from .generator import build_youtube_meta, generate_video

    _, _, topic = _select_topic(cfg, args)
    out = generate_video(topic, cfg.video, cfg.generate, date_label=_date_label())
    meta = build_youtube_meta(topic, cfg.generate, cfg.youtube)
    print(f"[gen] 完成: {out}")
    print(f"[gen] topic   : {topic.id}")
    print(f"[gen] title   : {meta.title}")
    print(f"[gen] tags    : {', '.join(meta.tags)}")
    print("[gen] ※アップロードはしていません。確認後 `daily` で投稿できます。")
    return 0


def _cmd_daily(cfg, args) -> int:
    if not cfg.generate:
        raise ConfigError("config に generate セクションがありません(自動生成に必要)")
    from .generator import build_youtube_meta, generate_video
    from .topics import mark_posted

    _, _, topic = _select_topic(cfg, args)
    out = generate_video(topic, cfg.video, cfg.generate, date_label=_date_label())
    meta = build_youtube_meta(topic, cfg.generate, cfg.youtube)
    vid = upload_video(out, meta, cfg.auth)
    mark_posted(cfg.generate.state_file, topic, vid)
    print(f"videoId={vid}")
    print(f"[daily] 投稿完了: {topic.id} / {meta.title}")
    return 0


def _cmd_topics(cfg, args) -> int:
    if not cfg.generate:
        raise ConfigError("config に generate セクションがありません")
    from .topics import load_state, load_topics, pick_topic, posted_ids

    gc = cfg.generate
    topics = load_topics(gc.topics_file)
    state = load_state(gc.state_file)
    done = posted_ids(state)
    today = pick_topic(topics, strategy=gc.selection, state=state)
    print(f"トピック数: {len(topics)} / 選択方式: {gc.selection}")
    print(f"本日の投稿予定: {today.id} / {today.title}\n")
    for t in topics:
        mark = "✓" if t.id in done else " "
        star = "★" if t.id == today.id else " "
        print(f" [{mark}]{star} {t.id:<24} {t.title}  (slides={len(t.slides)})")
    return 0


COMMANDS = {
    "build": _cmd_build,
    "upload": _cmd_upload,
    "run": _cmd_run,
    "gen": _cmd_gen,
    "daily": _cmd_daily,
    "topics": _cmd_topics,
    "auth": _cmd_auth,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ytauto", description="IT スライド動画の自動生成 & YouTube 自動配信"
    )
    parser.add_argument("command", choices=COMMANDS.keys(), help="実行するコマンド")
    parser.add_argument(
        "--config", "-c", default="config/config.yaml", help="設定ファイルのパス"
    )
    parser.add_argument(
        "--topic", "-t", default=None,
        help="トピック id を明示指定(gen/daily。省略時は選択方式に従う)",
    )
    args = parser.parse_args(argv)

    # 生成/トピック層の例外は遅延インポート(未使用コマンドで Pillow 等を読み込まない)
    from .generator import GenerateError
    from .topics import TopicError

    try:
        cfg = load_config(_resolve_config_path(args.config))
        return COMMANDS[args.command](cfg, args)
    except (ConfigError, EditorError, UploadError, GenerateError, TopicError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n中断しました。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
