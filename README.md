# ytauto — 素材動画の自動編集 & YouTube 自動配信

手持ちの動画/画像素材を設定ファイル通りに **自動編集** して 1 本の動画に仕上げ、
**YouTube Data API v3 (OAuth 2.0)** で自分のチャンネルへ **自動アップロード** する
Python パイプラインです。cron や GitHub Actions で **定期・無人配信** もできます。

```
素材(動画/画像/BGM)  ──▶  ytauto build  ──▶  output/final.mp4  ──▶  ytauto upload  ──▶  YouTube
        (assets/)          (ffmpegで編集)         (完成動画)          (OAuthで配信)      (自分のチャンネル)
```

---

## できること

- 複数の素材(動画・静止画)を**指定順に結合**
- 各素材の**トリミング**(start/end)・静止画の**表示秒数**指定
- 解像度/fps がバラバラな素材を出力仕様へ**自動正規化**(レターボックス)
- **BGM ミックス**(音量調整・動画長へ自動ループ・フェードアウト)
- 映像の**末尾フェードアウト**
- タイトル/説明/タグ/カテゴリ/公開範囲を設定して**アップロード**
- **予約公開**(`publish_at`)対応
- 一度認可すれば `token.json` を再利用して**無人実行**

---

## 1. セットアップ

### 前提ツール
- Python 3.10+
- **ffmpeg / ffprobe**(編集に必須)
  - macOS: `brew install ffmpeg`
  - Ubuntu/Debian: `sudo apt install ffmpeg`
  - Windows: <https://www.gyan.dev/ffmpeg/builds/> など

### インストール
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 設定ファイルを用意
```bash
cp config/config.example.yaml config/config.yaml
# config/config.yaml を編集して素材パスやメタデータを設定
```

---

## 2. YouTube アップロードの認証(OAuth 2.0)

> ⚠️ **秘密情報は絶対にコミットしないでください。** `client_secret.json` と
> `token.json` は `.gitignore` 済みです。

1. [Google Cloud Console](https://console.cloud.google.com/) でプロジェクトを作成
2. **「YouTube Data API v3」を有効化**
3. **OAuth 同意画面** を設定
   - ユーザーの種類: 外部 / テスト中でOK
   - **テストユーザー**に自分の Google アカウントを追加(公開審査なしで使えます)
4. **認証情報 → OAuth クライアント ID → アプリの種類「デスクトップ」** を作成
5. ダウンロードした JSON をリポジトリ直下に `client_secret.json` として保存
6. 初回認可を実行(ブラウザが開き、Google ログイン → 許可):
   ```bash
   python -m ytauto.cli auth --config config/config.yaml
   ```
   成功すると `token.json` が生成され、以降は自動で再利用されます。

---

## 3. 使い方

```bash
# 環境によっては先に: export PYTHONPATH=src

# 編集だけ(output/final.mp4 を生成)
python -m ytauto.cli build  --config config/config.yaml

# 既存の完成動画をアップロードだけ
python -m ytauto.cli upload --config config/config.yaml

# 編集してそのままアップロード(本番の1コマンド)
python -m ytauto.cli run    --config config/config.yaml
```

`pip install -e .` すると `ytauto build` / `ytauto run` のように短く呼べます。

---

## 4. 設定ファイルの要点(`config/config.yaml`)

| 項目 | 説明 |
|------|------|
| `video.width/height/fps` | 出力仕様。全素材がこれに正規化される |
| `video.clips[]` | 上から順に結合。`type: video/image`、`start/end`、`duration`(画像) |
| `video.bgm` | `path` / `volume`(0〜1)/ `fade_out`(秒) |
| `youtube.title/description/tags` | 動画メタデータ |
| `youtube.privacy_status` | `public` / `unlisted` / `private` |
| `youtube.publish_at` | 予約公開。`private` とセットで RFC3339(例 `2026-08-10T09:00:00+09:00`) |
| `auth.client_secret_file/token_file` | 認証ファイルのパス |

詳細はコメント付きの [`config/config.example.yaml`](config/config.example.yaml) を参照。

---

## 5. 定期・無人配信

### cron(ローカル/サーバー)
```cron
# 毎日 9:00 に実行
0 9 * * * cd /path/to/claude-test && PYTHONPATH=src .venv/bin/python -m ytauto.cli run -c config/config.yaml >> cron.log 2>&1
```

### GitHub Actions
[`.github/workflows/publish.yml`](.github/workflows/publish.yml) を同梱。
リポジトリの **Settings → Secrets** に以下を登録してください:

- `CLIENT_SECRET_JSON` … `client_secret.json` の中身まるごと
- `TOKEN_JSON` … ローカルで `ytauto auth` 済みの `token.json` の中身まるごと

> 素材が大きい場合は Git にコミットせず、Actions 内で外部ストレージ(S3/Drive 等)から
> 取得するステップを足すのがおすすめです。

---

## 注意・制約

- **API クォータ**: YouTube Data API の動画アップロードは 1 回あたり約 **1600 quota**。
  デフォルトの日次上限 10,000 では 1 日数本が目安です(Cloud Console で確認/申請可)。
- **未審査アプリ**: OAuth 同意画面が「テスト中」の場合、**テストユーザーに登録した
  アカウント**でのみ動作します。また refresh token が **7 日で失効**することがあります。
  継続運用するなら同意画面を「本番(公開)」にしてください。
- **著作権**: BGM・素材の権利にご注意ください。
- アップロードは既定で `privacy_status: private`。挙動を確認してから `public` にしてください。

---

## ディレクトリ構成

```
.
├── config/
│   └── config.example.yaml   # 設定テンプレート
├── assets/
│   ├── videos/               # 素材の動画/画像(gitignore)
│   └── bgm/                  # BGM(gitignore)
├── output/                   # 生成物(gitignore)
├── src/ytauto/
│   ├── config.py             # 設定の読み込み/検証
│   ├── editor.py             # ffmpeg による自動編集
│   ├── uploader.py           # YouTube OAuth アップロード
│   └── cli.py                # build / upload / run / auth
├── .github/workflows/publish.yml
├── requirements.txt
└── pyproject.toml
```
