"""トピック(ネタ)の読み込み・選択・投稿履歴の管理.

- トピックは YAML(config/topics.yaml)で管理する。
- 「今日どのトピックを出すか」は 2 方式:
    - date : 日付ベースの決定的ローテーション(状態ファイル不要)。
             GitHub Actions のような使い捨て環境でも毎日確実に別のネタになる。
    - queue: 状態ファイル(投稿済み ID)を見て、未投稿を上から順に選ぶ。
             ローカルなど状態を永続化できる環境向け。
"""

from __future__ import annotations

import datetime as _dt
import json
import os

import yaml

from .generator import Slide, Topic


class TopicError(Exception):
    """トピック読み込み/選択で失敗したときに送出."""


def load_topics(path: str) -> list[Topic]:
    """トピック YAML を読み込み Topic のリストを返す.

    指定ファイルが無ければ <stem>.example.yaml にフォールバックする
    (topics.yaml を作らなくても example のまま動かせる)。
    """
    if not os.path.exists(path):
        root, ext = os.path.splitext(path)
        example = f"{root}.example{ext}"
        if os.path.exists(example):
            path = example
        else:
            raise TopicError(
                f"トピックファイルが見つかりません: {path}\n"
                "config/topics.example.yaml をコピーして作成してください:\n"
                "  cp config/topics.example.yaml config/topics.yaml"
            )
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    raw = data.get("topics", [])
    if not raw:
        raise TopicError(f"トピックが空です: {path}")

    topics: list[Topic] = []
    seen_ids: set[str] = set()
    for i, t in enumerate(raw):
        tid = str(t.get("id") or f"topic-{i+1:03d}")
        if tid in seen_ids:
            raise TopicError(f"トピック id が重複しています: {tid!r}")
        seen_ids.add(tid)
        title = t.get("title", "")
        if not title:
            raise TopicError(f"トピック {tid!r} に title がありません")
        slides = [
            Slide(heading=s.get("heading", ""), bullets=list(s.get("bullets", []) or []))
            for s in (t.get("slides", []) or [])
        ]
        topics.append(
            Topic(
                id=tid,
                title=title,
                description=t.get("description", ""),
                tags=list(t.get("tags", []) or []),
                slides=slides,
            )
        )
    return topics


def load_state(path: str) -> dict:
    """投稿履歴(state)を読み込む. 無ければ空の構造を返す."""
    if not path or not os.path.exists(path):
        return {"posted": []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"posted": []}
    data.setdefault("posted", [])
    return data


def posted_ids(state: dict) -> set[str]:
    return {p.get("id") for p in state.get("posted", []) if p.get("id")}


def mark_posted(path: str, topic: Topic, video_id: str | None = None) -> None:
    """トピックを投稿済みとして state に追記する."""
    state = load_state(path)
    state["posted"].append(
        {
            "id": topic.id,
            "title": topic.title,
            "video_id": video_id,
            "at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        }
    )
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def pick_topic(
    topics: list[Topic],
    strategy: str = "date",
    state: dict | None = None,
    today: _dt.date | None = None,
    topic_id: str | None = None,
) -> Topic:
    """今日投稿するトピックを 1 件選ぶ.

    topic_id が指定されればそれを最優先(手動指定)。
    """
    if not topics:
        raise TopicError("トピックがありません")

    if topic_id:
        for t in topics:
            if t.id == topic_id:
                return t
        raise TopicError(f"指定された topic id が見つかりません: {topic_id!r}")

    if strategy == "queue":
        done = posted_ids(state or {"posted": []})
        for t in topics:
            if t.id not in done:
                return t
        # 全部投稿済みなら先頭に戻る(ループ運用)
        return topics[0]

    # 既定: 日付ベースの決定的ローテーション
    d = today or _dt.date.today()
    index = d.toordinal() % len(topics)
    return topics[index]
