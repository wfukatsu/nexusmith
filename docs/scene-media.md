# 説明用 3D シーンと短尺説明動画の制作・検証ガイド

本ドキュメントは、根拠の版まで追跡できる説明用 3D シーン（`model-scene`）と、絵コンテ・個別短尺ショット・字幕から編集および再検証できる説明動画（`film`）の手順と検査仕様をまとめたものです。

> **適用範囲と制約**
> - 3D シーンは構造・配置・寸法根拠の説明および可視化専用です。製造用 CAD の代替ではなく、幾何精度は保証しません（`accuracy_guaranteed: false`）。
> - 動画は無音・合成図表の短尺ショット編集専用です（1 ショット 15 秒以内、合計 60 秒以内、最大 12 ショット）。音楽、実在人物の映像・写真、長尺動画の一括生成は対象外です。
> - すべての生成コマンドは新規ディレクトリ（権限 `0700`）に出力し、既存ディレクトリを上書きしません。

---

## 1. 説明用 3D シーン（`model-scene`）

架空の設備構成例 [nexusmith/examples/model-scene-bay.json](../nexusmith/examples/model-scene-bay.json)（Modular Edge Cooling Bay）を使い、部品 ID、関係、寸法、単位、縮尺、配置、注記を編集用シーンと版付き根拠に対応付けます。

### 基本コマンド

```sh
work=$(mktemp -d)

# 架空設備の 3D シーンを生成して別経路読み戻し検査まで実行
nexusmith model-scene nexusmith/examples/model-scene-bay.json --out "$work/bay-3d"

# 出力済みディレクトリを入力仕様と照合して再検査
nexusmith model-scene nexusmith/examples/model-scene-bay.json --check "$work/bay-3d"

# 外部ツールで再出力した OBJ / glTF を別経路で読み戻し検査
nexusmith model-scene nexusmith/examples/model-scene-bay.json \
  --check "$work/bay-3d" --reexported "$work/reexported.obj"
```

### 旧版の指標比較例の再現

従来の提案入力 JSON（例：[nexusmith/examples/bakery.json](../nexusmith/examples/bakery.json) や [maintenance.json](../nexusmith/examples/maintenance.json)）をそのまま渡すと、旧版 `scene.py` 互換の指標比較モデル（`legacy-model.obj` / `legacy-scene.json`）を再現しつつ、拡張形式の `scene.json`、`model.gltf`、`preview.png`、`viewer.html`、`evidence-map.json`、`REBUILD.md` を合わせて出力します。

```sh
nexusmith model-scene nexusmith/examples/bakery.json --out "$work/bakery-3d"
```

### 寸法・配置の確度区分

部品ごとに寸法と配置の状態を明示し、未確認値には仮定または不明の注記を自動付与します。

| 項目 | 値 | 扱い |
|---|---|---|
| `dimension_status` | `known` | 検証済みの事実根拠（`kind: "fact"`, `verified: true`）が必須 |
| `dimension_status` | `assumed` | 仮定値として明記し、精度非保証の注記を付与 |
| `dimension_status` | `unknown` | 実寸は `null` とし、`placeholder_dimensions` で概念形状のみ描画。不明・精度非保証を明記 |
| `placement_status` | `measured` | 検証済みの配置根拠（`kind: "fact"`, `verified: true`）が必須 |
| `placement_status` | `conceptual` | 概念上の配置として色分け・注記し、実測座標と区別 |

`delivery.precision_guarantee: true` の指定や、顧客向け（`audience: "customer"`）シーンへの社内限定根拠・未承認素材の混入は拒否します。

### 出力ファイル

| 区分 | ファイル | 内容 |
|---|---|---|
| 編集用原本 | `scene.json`, `model.obj`, `model.mtl` | 部品・関係・寸法・単位・縮尺・向き・注記・根拠と編集可能な OBJ/MTL 形状 |
| 閲覧用形式 | `model.gltf`, `preview.png`, `viewer.html` | glTF 2.0（バイナリ内蔵・Y-up・メートル出力）、注記付き等角投影 PNG、外部通信なしのオフライン HTML ビューア |
| 権利・手順 | `rights.json`, `REBUILD.md` | 素材のライセンス・利用範囲・制限事項、再生成コマンドと入力ダイジェスト |
| 検査・追跡 | `inspection.json`, `evidence-map.json` | 別経路読み戻し検査結果、選択的更新（#81）向けの機械可読な根拠対応表 |

### 別経路読み戻し検査で検出する異常

`model.obj` と `model.gltf` の実バイト列（glTF の埋め込みバイナリ頂点バッファを含む）を独立パーサーで読み戻し、以下を検査します。

- `MISSING_PART` / `DUPLICATE_PART` / `UNEXPECTED_PART`: 部品の欠落・重複・未定義オブジェクト
- `UNIT_SCALE_MISMATCH`: 単位・縮尺ヘッダの相違、または頂点寸法の倍率ずれ（例：`mm` と `m` の取り違えによる 1000 倍誤差）
- `ORIENTATION_MISMATCH`: `up_axis` / `handedness` の相違、または Y-up / Z-up 軸入替・上下反転
- `LABEL_SWAP` / `LABEL_MISMATCH`: ラベル注記・`extras.label` の取り違え、およびコメント除去後でも幾何中心・外形の一致から検出する部品 ID 入替
- `EVIDENCE_CHANGED` / `EVIDENCE_SCOPE_INVALIDATED` / `ASSET_SCOPE_INVALIDATED`: 書き出し後の根拠変更や素材・根拠の利用範囲失効

---

## 2. 絵コンテ・短尺ショット動画（`film`）

架空案件例 [nexusmith/examples/film-bay.json](../nexusmith/examples/film-bay.json) を使い、絵コンテから個別ショット MP4、タイムライン、字幕（WebVTT / SRT）、連結済み完成動画を生成し、再生と整合性を検査します。

### 基本コマンド

```sh
work=$(mktemp -d)

# 絵コンテから個別ショット・字幕・完成動画を生成し、再生・整合性を検査
nexusmith film nexusmith/examples/film-bay.json --out "$work/bay-film"

# 既存ディレクトリの再生・整合性・権利変更を再検査
nexusmith film nexusmith/examples/film-bay.json --check "$work/bay-film"

# 単一ショット（例: SHOT-02）のみ再レンダリングして差し替え（他ショットは無再圧縮で保持）
nexusmith film "$work/updated-film.json" \
  --from-dir "$work/bay-film" --replace-shot SHOT-02 --out "$work/bay-film-v2"
```

### 絵コンテの記録と除外・納品保留

- 各場面の狙い（`goal`）、対象読者（`audience`）、根拠の版（`evidence_refs`）、表示値（`displayed_values`）、素材の権利（`asset_rights`）、尺（`duration_s`）を `storyboard.json` に記録します。
- 対象読者・用途に合わない根拠（`scope_excluded` / `out_of_purpose`）や未許諾・方針違反（音楽・実在人物）の素材は描画と表示値から自動除外し、`storyboard.json` の `excluded` に記録します。
- 必要な素材が**欠落**（`ASSET_MISSING`）、**期限切れ**（`ASSET_EXPIRED`）、**取消**（`ASSET_REVOKED`）、または**書き出し後に利用範囲が無効化**（`ASSET_SCOPE_INVALIDATED`）された場合、影響するショット ID と時間区間（`affected_intervals`）を示して `delivery: "held"` で納品を保留し、完成動画 `final.mp4` の納品連結を行いません。

### 出力ファイル

| ファイル | 内容 |
|---|---|
| `storyboard.json` | 各場面の狙い、対象読者、根拠の版、表示値、素材権利、尺、除外・保留履歴 |
| `shots/<SHOT_ID>.mp4`, `.json`, `.png` | 個別の無音 H.264 短尺ショット、描画要素バウンディングボックスと根拠メタデータ、代表フレーム PNG |
| `timeline.json`, `concat.txt` | 編集順、各ショットの時間範囲、クリップダイジェスト、FFmpeg concat マニフェスト |
| `subtitles.vtt`, `subtitles.srt`, `subtitles.json` | マスター時間軸に揃えた編集可能な字幕ファイル |
| `final.mp4` | 個別ショットを無再圧縮連結（`-c copy -an`）した完成動画（保留時は非生成） |
| `inspection.json`, `evidence-map.json`, `REBUILD.md` | 再生・整合性検査結果と目視確認項目、根拠対応表、再生成・単一ショット差し替え手順 |

### 再生・整合性検査の項目

`ffprobe` / `ffmpeg` による実ストリーム検査・各ショット中間フレームの実デコードと、字幕・レイアウト・時系列・単位の解析を行います。

| 検出コード | 内容 |
|---|---|
| `DISPLAY_SUBTITLE_MISMATCH` / `EVIDENCE_VALUE_MISMATCH` | 画面表示値と字幕の数値・単位の相違、または根拠台帳の表示値との相違 |
| `SUBTITLE_OVERLAP` / `INVALID_SUBTITLE_TIMING` / `SUBTITLE_OUT_OF_RANGE` | 字幕区間の重なり、逆転、動画尺の超過 |
| `SUBTITLE_MISSING` | 字幕が存在しないショット、空字幕、期待された字幕 ID の欠落 |
| `SCREEN_CLIPPING` / `TEXT_OVERLAP` | 描画テキスト・図表のセーフマージン外への画面切れ、字幕幅・行数の超過、文字同士の重なり |
| `CROSS_SCENE_UNIT_INCONSISTENCY` | 同一物理量（例：長さの `mm` と `m`）の場面間での単位不整合 |
| `TIMELINE_INCONSISTENCY` / `TIMELINE_GAP` / `TIMELINE_OVERLAP` | 場面間の時系列逆転（`flashback: true` 明示時を除く）、編集タイムラインの隙間・重複 |
| `UNEXPECTED_AUDIO_STREAM` / `PLAYBACK_PROBE_FAILED` / `PLAYBACK_DECODE_FAILED` | 音声トラック混入、破損・再生不能動画、フレームデコード失敗 |
| `EVIDENCE_CHANGED` / `ASSET_SCOPE_INVALIDATED` | 書き出し後の根拠改訂・値変更や素材権利範囲の無効化 |

自動検査が `ok` の場合でも、`review_items` に人の目視・編集確認項目を出力します（`delivery: "ready_for_review"`）。

---

## 3. 選択的更新（#81）向けの根拠対応表（`evidence-map.json`）

両モジュールは共通スキーマ `nexusmith/evidence-map@1` で `evidence-map.json` を出力します。

- `files`: 各出力ファイルの SHA-256 ダイジェスト、含まれる要素 ID、参照する版付き根拠・素材 ID
- `elements`: 各要素（`part:<ID>`, `relation:<ID>`, `annotation:<ID>`, `shot:<ID>`, `display:<SHOT>:<REF>`, `subtitle:<SUB_ID>`）と対象ファイル・根拠 ID の対応
- `by_ref`: 版付き根拠 ID や素材 ID から影響を受ける要素とファイル一覧を引く逆引き索引

これにより、根拠や素材の改訂時に影響する部品や単一ショットだけを特定して再生成できます。

---

## 4. テストコマンドと運用上の制限

### テスト実行

```sh
python3 -m unittest -v tests.test_model_scene tests.test_film tests.test_media_fonts
```

### 運用上の制限・セキュリティ

- `film` の動画生成・再生検査には `ffmpeg`（`libx264` 対応）および `ffprobe` が必要です。`model-scene` のプレビュー描画と `film` のフレーム描画には `Pillow` を使用します。
- `ffmpeg` / `ffprobe` の実行時は `cwd` を対象ディレクトリに固定し、`-protocol_whitelist` を `file` / `pipe` に制限し、シンボリックリンク・ハードリンク・親ディレクトリ参照・オプションや URL 形式のファイル名を拒否します。ユーザー指定パスを任意の FFmpeg 入力として渡しません。
- 日本語のタイトル、部品名、動画内のラベル、字幕の幅の計測には、端末にある Noto Sans JP などのフォントを使います。文字に対応する字形がなければ `MISSING_GLYPH` で対象の部品、ショット、字幕を示します。フォントのファイルは配布物に含めません。字幕は外付けのため、視聴者のプレーヤーでも改行と表示を確認してください。
- 最終納品前の表示品質、図の意味、表現の妥当性は必ず人が確認してください。

## 再利用と付属資料の検査

作品、場面、字幕に付けた根拠と素材の利用範囲を照合します。一つの字幕に許可されていない根拠が混在した場合、その字幕は使えません。モデルの素材も対象読者、用途、有効期限を確認します。編集済みの旧ショットを別の版に再利用する場合は、元の場面、映像、根拠と素材の対応が変わっていないことを確かめます。

生成直後と `--check` 実行時に、指定した3Dの出力形式や絵コンテの各ショットから必要なファイルを割り出します。ファイルから部品や字幕への参照、根拠から利用先への逆引きも再構成し、`evidence-map.json` と照合します。対応表に追記した添付物や、存在しないファイルを指す参照が見つかった場合は納品を保留します。

検査するフォルダには生成された一式だけを置きます。権利資料・字幕・ショットの変更や欠落、未知の添付物、シンボリックリンクがあれば、元の入力から新しい場所に再作成します。`--check` では入力ファイル自体のダイジェストも比較します。発行者の本人確認には別途署名などの証跡が必要です。
