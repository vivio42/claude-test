"""CLI: 編集 → アップロードのオーケストレーション.

使い方:
    python -m ytauto.cli build   --config config/config.yaml   # 編集のみ
    python -m ytauto.cli upload  --config config/config.yaml   # 既存動画をアップロードのみ
    python -m ytauto.cli run     --config config/config.yaml   # 編集してアップロード
    python -m ytauto.cli auth    --config config/config.yaml   # 認可(token.json 生成)のみ
"""

from __future__ import annotations

import argparse
import sys

from .config import ConfigError, load_config
from .editor import EditorError, build_video
from .uploader import UploadError, upload_video


def _cmd_build(cfg) -> int:
    build_video(cfg.video)
    return 0


def _cmd_upload(cfg) -> int:
    vid = upload_video(cfg.video.output, cfg.youtube, cfg.auth)
    print(f"videoId={vid}")
    return 0


def _cmd_run(cfg) -> int:
    build_video(cfg.video)
    vid = upload_video(cfg.video.output, cfg.youtube, cfg.auth)
    print(f"videoId={vid}")
    return 0


def _cmd_auth(cfg) -> int:
    # 認可フローを走らせて token.json を用意する(アップロードはしない)
    from .uploader import _build_service

    _build_service(cfg.auth)
    print("[auth] 認可完了。token.json を保存しました。")
    return 0


COMMANDS = {
    "build": _cmd_build,
    "upload": _cmd_upload,
    "run": _cmd_run,
    "auth": _cmd_auth,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ytauto", description="素材動画の自動編集 & YouTube 自動配信"
    )
    parser.add_argument(
        "command", choices=COMMANDS.keys(), help="実行するコマンド"
    )
    parser.add_argument(
        "--config", "-c", default="config/config.yaml", help="設定ファイルのパス"
    )
    args = parser.parse_args(argv)

    try:
        cfg = load_config(args.config)
        return COMMANDS[args.command](cfg)
    except (ConfigError, EditorError, UploadError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n中断しました。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
