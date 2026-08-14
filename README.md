# ytauto — IT スライド動画の自動生成 & YouTube 自動配信

**ITネタ(トピック)からスライド動画を自動生成**し、
**YouTube Data API v3 (OAuth 2.0)** で自分のチャンネルへ **自動アップロード** する
Python パイプラインです。実写素材が無くても「動画作成から投稿まで」を完結でき、
cron や GitHub Actions で **1日1投稿の無人運用** ができます。

```
config/topics.yaml   ──▶  ytauto daily  ──▶  スライド生成(Pillow)  ──▶  ffmpegで動画化  ──▶  YouTube
 (ITネタの一覧)              (1コマンド)        (タイトル/本文/アウトロ)     (BGM/フェード)      (自分のチャンネル)
```

2 つの使い方があります:

- **A. 自動生成モード(おすすめ・1日1投稿向け)** … `topics.yaml` に書いた
  ITネタを、スライド動画に自動生成してアップロード。素材を用意する必要なし。
- **B. 素材編集モード** … 手持ちの動画/画像/BGM を設定通りに結合・編集して
  アップロード。

---

## できること

**自動生成モード**
- ITネタ(見出し + 箇条書き)から**タイトル/本文/アウトロのスライドを自動描画**
- **日本語対応**(Noto Sans CJK 等を自動検出)・配色/ブランド名をカスタマイズ可
- タイトル・説明・タグを**トピックから自動生成**(共通の定型文/タグを合成)
- **日付ローテーション**でネタを毎日自動で切り替え(状態ファイル不要)

**編集・配信(共通)**
- 複数素材/スライドを**指定順に結合**、解像度/fps を出力仕様へ**自動正規化**
- **BGM ミックス**(音量調整・自動ループ・フェードアウト)、映像の**末尾フェード**
- タイトル/説明/タグ/カテゴリ/公開範囲を設定して**アップロード**、**予約公開**対応
- 一度認可すれば `token.json` を再利用して**無人実行**

---

## 1. セットアップ

### 前提ツール
- Python 3.10+
- **ffmpeg / ffprobe**(動画化に必須)
  - macOS: `brew install ffmpeg`
  - Ubuntu/Debian: `sudo apt install ffmpeg`
  - Windows: <https://www.gyan.dev/ffmpeg/builds/> など
- **日本語フォント**(自動生成でスライドに日本語を描くため)
  - Ubuntu/Debian: `sudo apt install fonts-noto-cjk`
  - macOS/Windows は標準の日本語フォントを自動検出します
  - 見つからない/変えたい場合は `config.yaml` の `generate.font` にフォントの
    パスを指定してください

### インストール
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 設定ファイル
`config/*.example.yaml` がそのまま既定値として使われるので、**すぐ試すだけなら
コピー不要**です(該当する `config/*.yaml` が無ければ example に自動フォールバック)。
カスタマイズしたいときだけコピーして編集します:

```bash
cp config/config.example.yaml config/config.yaml   # 配色・ブランド名・公開設定など
cp config/topics.example.yaml config/topics.yaml   # ITネタ(トピック)の追加/編集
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

> `--config` は省略可(既定 `config/config.yaml`。無ければ example を使用)。
> 環境によっては先に `export PYTHONPATH=src` が必要です。

### A. 自動生成モード(1日1投稿向け)

```bash
# トピック一覧と「本日の投稿予定」を確認
python -m ytauto.cli topics

# 今日のネタでスライド動画を生成(アップロードはしない → output/final.mp4)
python -m ytauto.cli gen

# トピックを指定して生成
python -m ytauto.cli gen --topic http-status-codes

# 生成してそのままアップロード(本番の1コマンド)
python -m ytauto.cli daily
```

### B. 素材編集モード

```bash
python -m ytauto.cli build    # 手持ち素材を編集して output/final.mp4 を生成
python -m ytauto.cli upload   # 既存の完成動画をアップロード
python -m ytauto.cli run      # 編集してそのままアップロード
```

`pip install -e .` すると `ytauto daily` のように短く呼べます。

---

## 4. ITネタ(トピック)の書き方 — `config/topics.yaml`

1 トピック = 1 動画です。`slides[]` の見出しと箇条書きがそのままスライドになります。

```yaml
topics:
  - id: "http-status-codes"          # 一意なID(投稿履歴の管理に使用)
    title: "3分でわかる HTTPステータスコード"   # 動画タイトル(100文字以内)
    description: "200/404/500 の意味を整理します。"
    tags: ["HTTP", "Web"]
    slides:
      - heading: "ステータスコードとは?"
        bullets:
          - "サーバが結果を3桁の数字で返す仕組み"
          - "先頭の数字で大分類がわかる"
      - heading: "よく出る3つ"
        bullets: ["200 OK", "404 Not Found", "500 Server Error"]
```

同梱の [`config/topics.example.yaml`](config/topics.example.yaml) に IT ネタを
8 本入れてあります。ネタを足すほど、日次ローテーションの周期が長くなります。

## 5. 設定ファイルの要点 — `config/config.yaml`

| 項目 | 説明 |
|------|------|
| `generate.topics_file` | トピック一覧のパス(既定 `config/topics.yaml`) |
| `generate.selection` | `date`=日付で自動ローテ(状態不要・推奨) / `queue`=未投稿を順に |
| `generate.brand` | スライド左上に出すチャンネル名 |
| `generate.theme` | 配色(`bg_top`/`bg_bottom`/`accent`/`text`/`muted`、6桁16進) |
| `generate.font` | フォントのパス(空なら日本語フォントを自動検出) |
| `generate.*_seconds` | タイトル/本文/アウトロの表示秒数 |
| `generate.description_footer` / `default_tags` | 全動画に共通で付ける説明文/タグ |
| `video.width/height/fps` | 出力仕様。全スライド/素材がこれに正規化される |
| `video.bgm` | `path` / `volume`(0〜1)/ `fade_out`(秒)。生成動画にも使えます |
| `youtube.privacy_status` | `public` / `unlisted` / `private` |
| `youtube.publish_at` | 予約公開。`private` とセットで RFC3339(例 `2026-08-10T09:00:00+09:00`) |
| `auth.client_secret_file/token_file` | 認証ファイルのパス |

> `daily`/`gen` ではタイトル・説明・タグは**トピックから自動生成**されるため、
> `youtube.title` はプレースホルダで構いません。`video.clips` も不要です。

詳細はコメント付きの [`config/config.example.yaml`](config/config.example.yaml) を参照。

---

## 6. 定期・無人配信(1日1投稿)

### cron(ローカル/サーバー)
```cron
# 毎日 9:00 に「今日のITネタ」を生成して投稿
0 9 * * * cd /path/to/claude-test && PYTHONPATH=src .venv/bin/python -m ytauto.cli daily >> cron.log 2>&1
```

### GitHub Actions
[`.github/workflows/daily-it.yml`](.github/workflows/daily-it.yml) を同梱(毎日 00:00 UTC
= 09:00 JST)。ffmpeg と日本語フォントの導入まで自動で行います。
リポジトリの **Settings → Secrets** に以下を登録してください:

- `CLIENT_SECRET_JSON` … `client_secret.json` の中身まるごと
- `TOKEN_JSON` … ローカルで `ytauto auth` 済みの `token.json` の中身まるごと

> 手持ち素材を編集する [`publish.yml`](.github/workflows/publish.yml) は手動実行専用です
> (毎日 2 本投稿されないよう、定期実行は daily-it.yml のみ)。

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
│   ├── config.example.yaml   # 設定テンプレート(自動生成の設定を含む)
│   └── topics.example.yaml   # ITネタ(トピック)のサンプル 8 本
├── assets/
│   ├── videos/               # 素材の動画/画像(gitignore・編集モード用)
│   └── bgm/                  # BGM(gitignore)
├── output/                   # 生成物(gitignore)
├── src/ytauto/
│   ├── config.py             # 設定の読み込み/検証
│   ├── generator.py          # トピック → スライド画像(Pillow)→ 動画生成
│   ├── topics.py             # トピック読込 / 日次選択 / 投稿履歴
│   ├── editor.py             # ffmpeg による結合・BGM・フェード
│   ├── uploader.py           # YouTube OAuth アップロード
│   └── cli.py                # gen / daily / topics / build / upload / run / auth
├── .github/workflows/
│   ├── daily-it.yml          # 自動生成を毎日投稿(定期実行)
│   └── publish.yml           # 手持ち素材を編集して投稿(手動)
├── requirements.txt
└── pyproject.toml
```
