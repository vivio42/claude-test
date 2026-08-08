"""YouTube Data API v3 を使った OAuth 2.0 アップロード.

- 初回は client_secret.json を使ってブラウザ/コンソールで認可し token.json を保存
- 2 回目以降は token.json(refresh token)を再利用するので無人実行が可能
"""

from __future__ import annotations

import os

from .config import AuthConfig, YouTubeConfig

# アップロードに必要な最小スコープ
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


class UploadError(Exception):
    """アップロード処理で失敗したときに送出."""


def _load_credentials(auth: AuthConfig):
    """token.json を読み、無ければ/期限切れなら OAuth フローで取得・保存する."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as e:  # pragma: no cover
        raise UploadError(
            "Google API ライブラリが未導入です。`pip install -r requirements.txt` を実行してください。"
        ) from e

    creds = None
    if os.path.exists(auth.token_file):
        creds = Credentials.from_authorized_user_file(auth.token_file, SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        if not os.path.exists(auth.client_secret_file):
            raise UploadError(
                f"OAuth クライアントが見つかりません: {auth.client_secret_file}\n"
                "Google Cloud Console で OAuth クライアント(デスクトップ)を作成し、"
                "ダウンロードした JSON をこのパスに置いてください。"
            )
        flow = InstalledAppFlow.from_client_secrets_file(
            auth.client_secret_file, SCOPES
        )
        # ローカルにブラウザがあれば自動、無ければコンソール認可にフォールバック
        try:
            creds = flow.run_local_server(port=0)
        except Exception:
            creds = flow.run_console()

    with open(auth.token_file, "w", encoding="utf-8") as f:
        f.write(creds.to_json())
    os.chmod(auth.token_file, 0o600)
    return creds


def _build_service(auth: AuthConfig):
    from googleapiclient.discovery import build

    creds = _load_credentials(auth)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload_video(video_path: str, meta: YouTubeConfig, auth: AuthConfig) -> str:
    """動画をアップロードして videoId を返す."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    if not os.path.exists(video_path):
        raise UploadError(f"アップロード対象が見つかりません: {video_path}")

    service = _build_service(auth)

    status: dict = {"privacyStatus": meta.privacy_status}
    if meta.publish_at:
        status["publishAt"] = meta.publish_at  # RFC3339 (例: 2026-08-10T09:00:00+09:00)
    status["selfDeclaredMadeForKids"] = meta.made_for_kids

    body = {
        "snippet": {
            "title": meta.title,
            "description": meta.description,
            "tags": meta.tags,
            "categoryId": meta.category_id,
        },
        "status": status,
    }

    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    request = service.videos().insert(
        part="snippet,status", body=body, media_body=media
    )

    print(f"[upload] アップロード開始: {video_path}")
    response = None
    try:
        while response is None:
            progress, response = request.next_chunk()
            if progress:
                print(f"[upload] {int(progress.progress() * 100)}% ...")
    except HttpError as e:
        raise UploadError(f"YouTube API エラー: {e}") from e

    video_id = response["id"]
    print(f"[upload] 完了: https://youtu.be/{video_id}")
    return video_id
