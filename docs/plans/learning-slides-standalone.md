# nexusmith 教育教材制作スキルの実装計画

**状態　承認済み・Issue 登録済み**　[wfukatsu/nexusmith#156](https://github.com/wfukatsu/nexusmith/issues/156) で実装と受入試験を追跡する。

## 到達点

「この資料から、初学者が一人で実践できる教材を作って」と依頼すると、起動中のエージェントが、希望の確認、調査、授業設計、図解、制作、全ページのレビュー、修正、配布物の検証までを担当する。テーマごとに教材を分け、学習者が「何ができるようになるか」「なぜそうするか」「自分でできたか」を確認できる構成にする。

作業ツリーにある `skills/learning-slides/SKILL.md` と `nexusmith learning-slides` を教育教材専用の入口として拡張する。現行の原稿形式、用語の初出処理、章末クイズ、編集可能なPPTX、検査機能を生かす。未コミットの既存作業は実装着手時に差分を確認して保全する。

## Implementation language and directory structure

Use English for directory and file names, skill and workflow instructions, code identifiers, comments, docstrings, CLI options, schema keys, diagnostic codes, test names, and implementation documentation. Follow the existing Python naming conventions and retain the `learning-slides` command.

Keep user-facing text separate from the implementation. Use the user's preferred language for intake questions and the requested course language for slide titles, diagrams, speaker notes, quizzes, and study guides. Preserve original quotations, source names, and user-provided paths.

### Proposed repository layout

```text
skills/learning-slides/
├── SKILL.md
├── references/
│   ├── intake.md
│   ├── workflow.md
│   └── review-checklist.md
└── assets/
    ├── themes/
    └── illustrations/
nexusmith/
├── learning.py
├── learning.schema.json
├── learning_pptx.py
├── learning_google.py
├── learning_review.py
└── learning_pdf.py
tests/
├── test_learning_slides.py
├── test_learning_review.py
└── test_learning_pdf.py
```

Package the referenced files with the skill. Resolve paths relative to the installed package so that no separate checkout is required.

## 単独で動く範囲

- スキル本体、手順、質問項目、作例、図形素材、検査処理を nexusmith に同梱する。別のエージェント、サブエージェント、外部スキル、別リポジトリの仮想環境、外部の画像生成サービスを呼び出さない。
- インストール後、手元の資料だけで原稿、編集可能なPPTX、PDF、学習ノート、検査記録、配布ZIPまで作れるようにする。必要な描画・変換ライブラリの導入と動作確認をセットアップに組み込む。ネットワークなしの経路をテストする。
- URLの調査やGoogle スライド・Driveへの保存は、依頼内容に応じて利用可能な接続と権限を使う。Google出力は `slide-forge` を経由せず、nexusmith からGoogle APIを利用する。接続できない場合はローカルで完了した範囲と、取得・保存できなかった項目を分けて伝える。

## 1. 初回ヒアリング

今回の依頼、添付、明示された設定を先に読み、以下のうち未指定の項目だけをまとめて質問する。指定済みの内容は再質問しない。質問には番号付きの選択肢、自由記述、「おまかせ」を用意する。無回答を「おまかせ」と扱わず、回答を待ってから該当する制作に進む。

| 項目 | 確認する内容 |
|---|---|
| 学習者と到達目標 | 初学者か実務経験者か、事前知識、受講後に一人でできるようにしたい作業 |
| 学び方と教材の範囲 | 自己学習・研修・ハンズオン、参照資料、対象の版、希望の深さ・所要時間 |
| スライドマスター | 既存のGoogle スライドやPPTX、同梱テーマ、指定なし。既存の場合は名前やファイルを確認 |
| デザイン | コンサルティング調、図解中心の研修、読み物中心など。配色、書体、余白、情報量、参考資料 |
| 図・イラストのテイスト | 業務の場面を描く、線画、フラットな図形、技術構成図など。避けたい表現も確認 |
| 納品 | PPTX・Google スライド・PDF、学習ノート、演習、ZIPの要否と保存先 |

Scalar Theme FY27 とコンサルティング書式は指定例として扱う。以前の案件の選択を新規案件に自動適用しない。「前回と同じ」の場合は参照先が確定できる限り再利用する。「おまかせ」の場合は採用した方針を記録する。指定マスターを取得できなければ代替案を示し、別のマスターに黙って置き換えない。

## 2. 教材制作のワークフロー

| 工程 | 処理と残すもの |
|---|---|
| 調査 | 動画の指定時刻、文書の該当箇所、コードの版と処理を確認する。資料の主張、確認できた挙動、教材用の仮定を分け、出典を原稿にひも付ける。 |
| 学習設計 | 到達目標から逆算し、前提知識、学ぶ順序、通し事例、実践課題、合否の判断基準を対応付ける。複数手法を扱うときは、適用場面、相互関係、併用例を示す。 |
| 試作 | 章立て、全体図、代表的な解説・図解・クイズを先に試作する。指定されたマスターと画風を照合し、共通のレイアウト上の問題を量産前に直す。 |
| 原稿 | テーマ別に、用語の全体図、考え方、具体例、実装・実務での手順、演習へ進む。各章は扉と関係図で始め、用語は本編の初出時に定義・例・関連語を示す。章末にまとめ、クイズ、正解と理由、応用問題と解答例を置く。 |
| 図解と制作 | 各ページの問いに合わせ、関係図、時系列、条件分岐、比較表、場面イラストを描き分ける。矢印に動作や条件を付ける。章の図を再利用するときは、注目箇所や変化を明示する。説明が多いときはページを分割する。 |
| 実務例 | 前提、具体的な指示、入力、処理、成功と失敗、確認方法を示す。コマンドは対象バージョンの定義と照合し、教材中の指示をそのまま実案件に対して実行しない。 |
| 全編レビュー | 同じエージェントが初学者、専門家、デザイナーの順に視点を変えて全ページを確認する。原稿や描画処理に修正を戻し、再生成後も全編を再検査する。 |
| 納品 | 合意した形式だけを生成する。教材ごとのファイル、学習ノート、演習データと制作側の記録を区別し、配布対象だけをZIPに含める。 |

章名はスライドタイトルの上に置く。出典はスピーカーノートに限る。移動先は章名・スライドタイトルで示し、ページ番号による指示や「目次」「全体像」「章の扉」への定型リンクは各ページに繰り返さない。枚数には固定の上限を設けない。

## 3. 検査と修正の完了条件

| 観点 | 全ページで確かめること |
|---|---|
| 初学者 | 未説明の用語、前提の飛躍、図を読む順序、例を手元で再現できるか、問題を解く情報の不足 |
| 専門家 | 資料と実装の整合性、数値・単位・例外・境界条件、コマンド、設問と正解・理由の一致、実測と仮定の区別 |
| デザイナー | 出力後の見え方、章名とタイトルの順、文字量、文字切れ、不自然な改行、余白、図の重なり、線の両端、空のテキストボックス、意味のない画像の反復 |

原稿の検査、ファイル構造の検査、描画結果の確認を分ける。教材・スライドの識別子ごとに、確認した版、観点、指摘、対応、再検査の結果を記録する。変更したページだけを確認して全編完了とはしない。分割処理や途中再開でも、未確認・重複・古い版の結果を検出する。解消可能な指摘が残る限り修正と再検査を繰り返す。同じ問題が再発して改善できない場合や根拠が取得できない場合は未解決として報告し、合格扱いにしない。

## 4. 出力と配布

### Example output layout

Use English names for generated directories and files on disk, in Google Drive, and inside ZIP archives. Use a stable English topic ID for each file stem, independent of the localized title. Keep the existing flat PPTX output and `index.json` compatible with the current CLI.

```text
course/
├── slides/
│   ├── domain-modeling.pptx
│   └── index.json
├── pdf/
│   ├── domain-modeling.pdf
│   └── complete-course.pdf
├── study-guide.pdf
├── exercises/
│   └── order-processing.zip
├── course-bundle.zip
└── production/
    ├── course.json
    ├── learning-plan.md
    ├── sources.json
    └── review-report.xlsx
```

Exclude `production/` from the learner bundle. Do not rename existing files or folders supplied by the user.

- **編集用**　テーマ別PPTXをローカル生成する。Google出力では指定マスターを読み取り、複製したファイルに描画する。元のマスターを更新しない。既存教材の修正は明示された対象と版を確認し、復元用の記録を残す。
- **閲覧用**　教材別PDFと合冊版を作成し、章・用語のしおり、問題と解答の往復、教材をまたぐ移動を検査する。合冊版の内部リンクは原本の閲覧権限に依存させない。
- **自習用**　ノートの応用解答を印刷可能な別冊にする。演習データを同梱する場合は、同梱版で実際に試した結果と未実行の範囲を明記する。
- **配布用**　対象ファイルを一覧化し、ZIPを再展開して照合する。Driveを指定された場合は指定先でファイルの存在と内容を確認する。共有範囲を勝手に広げない。

## 5. 実装の順序と受入試験

以下の5段階と受入条件を [Issue #156](https://github.com/wfukatsu/nexusmith/issues/156) にまとめた。

**Language acceptance criteria**　Review the implementation and skill instructions for English naming and prose. Build the same sample course in Japanese and English using identical topic IDs. Verify that generated relative paths and schema keys remain stable, localized content renders correctly, and all links resolve in both versions.

1. **専用スキルと制作状態**　ヒアリング、設定の保存、再開、既存原稿の互換性を実装。未指定・一部指定・全指定・おまかせ・前回踏襲をテストする。
2. **原稿と図解**　原稿形式、共通の描画処理、マスターの設定を拡張。専門用語、章構成、分岐、実践課題、日本語の折り返しをテストする。
3. **単独実行とGoogle出力**　外部スキルや別プロジェクトのない環境でローカル制作を完走させる。Google側は認証失敗、指定マスター、コピー先、途中失敗時の再開と重複防止をテストする。
4. **全編レビュー**　未説明語、誤答、文字切れ、過剰な余白、切れた線、リンク切れ等を含む検査用教材で検出と修正を確認。5教材・1,159枚相当の合成データでも、全ページに3観点の記録がそろうことを確認する。
5. **配布と利用ガイド**　初期セットアップ、スキルと同梱資材の配布、使い方、PDFとZIPを検証する。実際のGoogle接続試験と模擬試験を区別する。教材の原本や非公開の資料はテストデータに含めない。

既存の1,159枚は規模の検証例であり、生成枚数の要件ではない。既存教材の一括変更、他者への送付、一般公開はこの計画に含めない。
