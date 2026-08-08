"""ffmpeg を使った素材動画の自動編集.

各素材を出力仕様(解像度/fps)に正規化 → 結合 → BGM 合成 → フェードを行う。
解像度や音声の有無が異なる素材でも破綻しないよう、各クリップを一旦
中間 MP4 に再エンコードしてから concat demuxer で連結する。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

from .config import Bgm, Clip, VideoConfig


class EditorError(Exception):
    """編集処理で失敗したときに送出."""


def _require(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise EditorError(
            f"'{tool}' が見つかりません。ffmpeg をインストールしてください "
            "(macOS: brew install ffmpeg / Ubuntu: sudo apt install ffmpeg)"
        )
    return path


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise EditorError(
            "ffmpeg コマンドが失敗しました:\n"
            f"  cmd: {' '.join(cmd)}\n"
            f"  stderr(末尾):\n{proc.stderr[-1500:]}"
        )


def probe_duration(path: str) -> float:
    """ffprobe でメディアの長さ(秒)を取得."""
    ffprobe = _require("ffprobe")
    proc = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "json", path,
        ],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise EditorError(f"ffprobe に失敗: {path}\n{proc.stderr[-800:]}")
    try:
        return float(json.loads(proc.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError) as e:
        raise EditorError(f"長さの取得に失敗: {path} ({e})")


def _normalize_clip(
    ffmpeg: str, clip: Clip, index: int, vc: VideoConfig, workdir: str
) -> str:
    """1 クリップを出力仕様に正規化した中間 MP4 を作り、そのパスを返す."""
    if not os.path.exists(clip.path):
        raise EditorError(f"素材が見つかりません: {clip.path}")

    out = os.path.join(workdir, f"clip_{index:03d}.mp4")
    # letterbox しつつ指定解像度に収める共通の映像フィルタ
    scale = (
        f"scale={vc.width}:{vc.height}:force_original_aspect_ratio=decrease,"
        f"pad={vc.width}:{vc.height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"setsar=1,fps={vc.fps},format=yuv420p"
    )

    if clip.type == "image":
        # 静止画 → duration 秒の無音付き動画
        cmd = [
            ffmpeg, "-y",
            "-loop", "1", "-t", f"{clip.duration}", "-i", clip.path,
            "-f", "lavfi", "-t", f"{clip.duration}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-vf", scale,
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            "-shortest", out,
        ]
        _run(cmd)
        return out

    # 動画クリップ
    trim_in: list[str] = []
    if clip.start is not None:
        trim_in += ["-ss", f"{clip.start}"]
    if clip.end is not None:
        start = clip.start or 0.0
        trim_in += ["-t", f"{max(0.0, clip.end - start)}"]

    # concat の一貫性のため全クリップに同一仕様の AAC 音声を持たせる。
    # 元素材に音声が無ければ anullsrc(無音)を合成音声として付与する。
    if _has_audio_stream(clip.path):
        cmd = [
            ffmpeg, "-y",
            *trim_in, "-i", clip.path,
            "-vf", scale,
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            out,
        ]
    else:
        cmd = [
            ffmpeg, "-y",
            *trim_in, "-i", clip.path,
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-vf", scale,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            "-shortest",
            out,
        ]
    _run(cmd)
    return out


def _has_audio_stream(path: str) -> bool:
    ffprobe = _require("ffprobe")
    proc = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-select_streams", "a",
            "-show_entries", "stream=index",
            "-of", "csv=p=0", path,
        ],
        capture_output=True, text=True,
    )
    return bool(proc.stdout.strip())


def _concat(ffmpeg: str, clip_paths: list[str], workdir: str) -> str:
    """正規化済みクリップを concat demuxer で無劣化連結."""
    listfile = os.path.join(workdir, "concat.txt")
    with open(listfile, "w", encoding="utf-8") as f:
        for p in clip_paths:
            f.write(f"file '{os.path.abspath(p)}'\n")

    out = os.path.join(workdir, "concat.mp4")
    _run([
        ffmpeg, "-y",
        "-f", "concat", "-safe", "0", "-i", listfile,
        "-c", "copy", out,
    ])
    return out


def _mix_bgm_and_finalize(
    ffmpeg: str, video_path: str, bgm: Bgm | None, vc: VideoConfig
) -> None:
    """BGM ミックスと映像フェードをかけて最終出力を書き出す."""
    total = probe_duration(video_path)
    os.makedirs(os.path.dirname(os.path.abspath(vc.output)) or ".", exist_ok=True)

    vfilters: list[str] = []
    if vc.fade_out and vc.fade_out > 0:
        start = max(0.0, total - vc.fade_out)
        vfilters.append(f"fade=t=out:st={start:.3f}:d={vc.fade_out}")
    vf = ",".join(vfilters) if vfilters else None

    if bgm is None:
        cmd = [ffmpeg, "-y", "-i", video_path]
        if vf:
            cmd += ["-vf", vf]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", vc.output]
        _run(cmd)
        return

    if not os.path.exists(bgm.path):
        raise EditorError(f"BGM が見つかりません: {bgm.path}")

    # BGM は動画長にループ/カット。元音声と BGM をミックス。
    afilter_parts = [
        f"[1:a]volume={bgm.volume},aloop=loop=-1:size=2e9,atrim=0:{total:.3f}[bgm]",
    ]
    if bgm.fade_out and bgm.fade_out > 0:
        st = max(0.0, total - bgm.fade_out)
        afilter_parts[0] = (
            f"[1:a]volume={bgm.volume},aloop=loop=-1:size=2e9,"
            f"atrim=0:{total:.3f},afade=t=out:st={st:.3f}:d={bgm.fade_out}[bgm]"
        )
    afilter_parts.append(
        "[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=0[aout]"
    )
    filter_complex = ";".join(afilter_parts)

    cmd = [
        ffmpeg, "-y",
        "-i", video_path,
        "-i", bgm.path,
        "-filter_complex", filter_complex,
        "-map", "0:v:0", "-map", "[aout]",
    ]
    if vf:
        cmd += ["-vf", vf]
    cmd += [
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", vc.output,
    ]
    _run(cmd)


def build_video(vc: VideoConfig) -> str:
    """設定に従って動画を編集し、最終出力パスを返す."""
    ffmpeg = _require("ffmpeg")
    _require("ffprobe")

    workdir = tempfile.mkdtemp(prefix="ytauto_", dir=".work" if os.path.isdir(".work") else None)
    try:
        print(f"[editor] {len(vc.clips)} 個のクリップを正規化中...")
        normalized = [
            _normalize_clip(ffmpeg, clip, i, vc, workdir)
            for i, clip in enumerate(vc.clips)
        ]

        print("[editor] クリップを結合中...")
        concatenated = _concat(ffmpeg, normalized, workdir)

        print("[editor] BGM ミックス / フェード処理中...")
        _mix_bgm_and_finalize(ffmpeg, concatenated, vc.bgm, vc)

        print(f"[editor] 完成: {vc.output}")
        return vc.output
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
