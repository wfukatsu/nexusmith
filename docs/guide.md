# nexusmith 利用ガイド

[README の手順](../README.md)で導入した後、リポジトリのルートで `source .venv/bin/activate` を実行すると、以下の `nexusmith` コマンドを使えます。プラグイン内では `sh scripts/nexusmith setup` で用意した環境を使います。Python を指定する場合は `NEXUSMITH_PYTHON=python3.11` を setup と実行の両方で指定します。

動画や実装から研修教材を作る場合は、[自己学習用のスライドを作る](./learning-slides.md)を参照してください。

## 架空案件の訂正から再開まで

```sh
work=$(mktemp -d)
case_dir="$work/maintenance"
nexusmith demo --out "$case_dir"
nexusmith preview "$case_dir" F-012 100000000 --reason "見積書の年間保守費が訂正された"
nexusmith confirm "$case_dir" CHG-001
nexusmith apply "$case_dir" CHG-001
nexusmith build "$case_dir"
nexusmith verify "$case_dir"
nexusmith review "$case_dir"
nexusmith history "$case_dir" --revision 1
nexusmith resume "$case_dir"
```

`confirm` は端末で本人が差分を読み、表示された確認文字列を入力する操作です。承認、差し戻し、却下はそれぞれ `--response approve`、`--response return`、`--response reject` で記録します。人の操作をプラグインに代行させないでください。上の例では、予算上限5.5億円に対する5年分の見込額が6億円から5億円に変わり、判定は不適合から適合へ変わります。旧版の資料は残ります。

案件ディレクトリは所有者だけがアクセスできる場所を指定します。未作成なら権限 0700 で作成します。案件を Git 管理する場合は、確認済みの `ledger.json` や原稿を顧客別の非公開リポジトリに取り出します。原本、データベース、他の顧客の資料をプラグインのリポジトリに入れないでください。

| 場所 | 用途 |
|---|---|
| `history.sqlite` | 案件 UID、業務版、進捗版、操作ごとのスナップショット、確認と応答の履歴 |
| `inbox/` | 当該案件で利用を許可された原本の写し、引用データ、担当者の回答 |
| `draft-版-識別子/` | 毎回新規作成する資料一式。処理が中断した場合は status に記録されたディレクトリだけを採用 |

どちらのホストでも、同じローカルの案件ディレクトリを指定して `status` または `resume` を実行できます。操作の再送には同じ operation_id と同じ内容を使います。更新競合時は最新の版を取得し、変更案から作り直します。完了済みの task は再精算しません。

## 自分の案件を作る

```sh
nexusmith example bakery > "$work/brief.json"
nexusmith evaluate "$work/brief.json"
case_dir="$work/bakery"
nexusmith run "$work/brief.json" --customer sample --project order --out "$case_dir"
nexusmith confirm "$case_dir" question
nexusmith plan "$case_dir"
```

実案件では [保守費](../nexusmith/examples/maintenance.json) または [パン屋](../nexusmith/examples/bakery.json) の架空の記述と根拠をすべて置き換えます。CLI は入力された問い、比較案、反証、適合・不適合それぞれの提言、次の確認事項を使います。これらの文章はホストまたは担当者が調査し、作成します。

| 入力 | 意味 |
|---|---|
| title、question、owner | 案件名、判断する問い、確認先。各36文字まで |
| alternative、challenge、pass、fail、next | 比較する選択肢、反証、条件別の提言、次の行動。各100文字まで |
| flow、metrics | 順に接続する2〜6個の工程、提案で強調する1〜3個の数値 ID |
| topics | 例は `["sales","finance","legal","scalar","ai","security"]`。役割 ID も指定可能 |
| nodes | 事実 F、仮定 AS、計算 CALC、推定 E、必須条件 CR の辞書。ID は英字、ハイフン、3〜6桁の番号 |
| value、source | 葉の値は十進数の文字列、未確認なら null。出典名、版、引用位置または仮定の理由を source に記入 |
| unit、tax | サンプルの単位は `JPY`（円）、`year`（年）、`ratio`（比率）、`order/day`（件/日）など。判定には `verdict` を使います。税区分は including または excluding。異なる次元や税込・税抜の直接比較は停止 |
| op、inputs | 加減乗除は add、subtract、multiply、divide。転記は copy、切り上げは ceil。比較は le、lt、ge、gt、eq。inputs は順序付きの参照 ID |
| checks | 既存説明が主張する判定。例としてパン屋で `{"CR-002":false}` を指定すると、利益率30%の試算と矛盾するため制作を保留 |
| scope | 既定は internal。顧客用に許諾済みの内容だけを customer とする。各 node にも指定でき、派生値は入力の制限を継承 |

`evaluate` は未丸めの分数、表示値、基準別の判定、質問、説明との矛盾を返します。いずれかの必須条件が不適合なら不適合案を選び、未確認値、ゼロ除算、原本の競合があれば制作を保留します。パン屋の利益率を `AS-002` で 0.30 から 0.25 に変更すると、悪化時の回収期間は21.62か月から25.95か月に延び、最低注文数は23件から28件になります。

<a id="calculation-inputs"></a>

### 重要な計算前提の転記を確かめる

「重要な計算前提」は、`metrics` に指定した指標か、いずれかの必須条件 `CR` から計算式をたどって到達できる事実 `F` と仮定 `AS` です。比較する上限値や、指標が直接参照する事実も含みます。複数の計算で使う前提は媒体ごとに1回掲載します。

生成時に PowerPoint、Word、`analysis.md`、`qa.md` に **Calculation inputs** を追加します。根拠 ID と版、種別、項目名、数値と単位、指定があれば税区分、出典または仮定の理由を掲載します。`source` の内容も読者に見えるため、対象読者に開示できる記述を使ってください。Excel は `Cost` シートの値、単位、税区分、参照、数式を別途検査します。

```sh
nexusmith verify "$case_dir"
```

下書きがある案件で実行します。モデルは起動しません。`issues` の `file` と `path` が媒体と場所、`ref` が必要な根拠の版、`fields` が差分のある欄、`required_by` が影響を受ける指標と判定条件です。パン屋の悪化時注文数 `AS-004@1` が欠けた場合は、回収期間 `E-002@1` と判定 `CR-002@1` が表示されます。

| コード | 確認すること |
|---|---|
| `MISSING_CALCULATION_INPUT` | 前提の行・図形や必須欄が欠けている。本文に同じ数値があっても、対応する前提を特定できなければ保留 |
| `CALCULATION_INPUT_MISMATCH` | 版、項目名、数値、単位、税区分、出典などが台帳と異なる |
| `DUPLICATE_CALCULATION_INPUT` | 同じ前提が同じ媒体の前提欄に複数ある |

旧版でも現在の基準で検査します。手編集は退避し、根拠に誤りがあれば訂正手続きを行います。制作条件がそろったら `nexusmith build "$case_dir"` で別の下書きを生成し、再検査と独立検証を行います。重大指摘が残っている場合は先に解決してください。既存の承認だけで再検査を省略することはできません。

数値の意味や、計算式に含めなかった費用の妥当性は、反証・検証担当と人が確認します。[実モデルでの再検証](../reports/calculation-inputs-20261225/README.md)では、日次注文数と利益率が正しく転記されていても、純増注文の定義に関する指摘が残りました。

## 担当の選定と回答

`nexusmith roles` で [83役](../nexusmith/roles.json) の問いと確認点を検索できます。`nexusmith roles aws azure gcp oci onprem finops devsecops ux roadmap research admin` のように絞り込めます。Scalar を扱う場合は `scalar` を指定して、データ戦略、製品を使わない構成と製品案の担当を分けます。

| モード | 進め方 |
|---|---|
| Auto | run または demo で社内検討用の下書きまで生成。納品候補に進めるときは plan と担当確認を実行 |
| Guided | 既定。問いを confirm question で確認し、分析・反証の後に confirm recommendation、検証後に confirm handover を実行 |
| Strict | 問いの確認後に resume で開始。plan 後に confirm plan、制作前に confirm recommendation と confirm production、検証前に confirm review、最後に confirm handover を実行 |

表中の confirm は `nexusmith confirm "$case_dir" question` のように案件パスを付けます。以下の並列実行と手動登録のどちらでも同じ承認が必要です。

<a id="parallel"></a>

### 専門家を自律的に並列実行する

まず、架空案件で担当と順序を確認します。Auto で `--defer-build` を付けると、初回の下書き作成を反証の後まで延期できます。`--dry-run` は案件を変更せず、ホストも起動しません。

```sh
work=$(mktemp -d)
case_dir="$work/team"
nexusmith example bakery > "$work/brief.json"
nexusmith run "$work/brief.json" --customer sample --project order --out "$case_dir" --mode Auto --defer-build
nexusmith parallel "$case_dir" --host codex --dry-run
```

実行には認証済みの `codex` または `claude` を PATH に用意します。**実行すると、指定したホストのモデルに案件の情報が渡り、利用料が発生する場合があります。** 問い、根拠台帳の全行と出典、工程に応じた提言、先行担当の回答、成果物の抜粋を扱える接続先か確認してください。社内用の根拠も含みます。コネクタの利用や原本の取得は、権限を持つ人またはアドミが事前に行います。

```sh
nexusmith parallel "$case_dir" --host codex --jobs 3
nexusmith status "$case_dir"
```

Claude Code の場合は `--host claude` に置き換えます。担当ごとに別のプロセスと一時ディレクトリを使い、ツールの使用と再委任を制限します。担当は今回の入力だけで判断し、不足情報を質問として返します。

Codex は `--ignore-user-config`、Claude Code は `--safe-mode` で起動します。普段の設定ファイルだけにあるモデルや接続先が使われない場合があります。専用の接続先が必要な場合は `OPENAI_BASE_URL` または `ANTHROPIC_BASE_URL` と接続先の認証設定を確認してください。

| 工程 | 実行内容 |
|---|---|
| 独立分析 | 案件の topics と必要な成果物から担当を選び、他の助言役の回答を見せずに並列実行します。Scalar 案と製品を使わない案も別々に評価します。 |
| 統合・反証 | O01 が意見の相違と理由を整理し、続いて Q01 が統合結果と重大な異論を検討します。major、critical の指摘が残ると制作を止めます。 |
| 制作 | 媒体ごとの担当が構成や表現上の注意点を並行して返します。CLI は台帳と入力済みの原稿から資料を生成します。同じ版の下書きがある場合は再利用します。 |
| 検証 | Q03 が Excel の値と数式、Q04 が各媒体から読み戻した本文や図の構造を独立に検査します。さらに別の Python プロセスが数値を検算します。 |

各担当の所見、根拠の版、仮定、反証、未解決の質問は `result.specialists` に残ります。専門家の回答が台帳の数値や原稿を自動で書き換えることはありません。提言を変更する場合は、根拠や原稿を見直してから再検証します。

#### 業務上の判定と制作の可否

`parallel` と `status` は、計算した業務上の判定を `result.verdict` に、専門家が制作や引き渡しを止めた理由を `result.blocking_issues` に返します。例えば予算超過を正しく報告する場合は `fail` でも制作できます。予算内でも、契約にない保証を断定する原稿は保留します。

専門家は `concerns` に、指摘の種類、対象の主張、版付きの根拠 ID、問題となる理由、修正方法を記録します。CLI は指摘ごとに次の規則を適用し、最も重い指摘を担当の重大度にします。

| 指摘の種類 | 重大度 | 扱い |
|---|---|---|
| 指摘なし | `none` | 進行 |
| 表現や留保の明確化 `clarification` | `minor` | 所見に残して進行 |
| 判断に必要な証拠の不足 `missing_evidence`、根拠を超える主張 `unsupported_claim`、重要な条件の欠落 `material_omission` | `major` | 保留し、根拠と原稿を再確認 |
| 根拠との矛盾 `contradiction`、利用・開示範囲の違反 `scope_violation` | `critical` | 保留し、誤りや権限の問題を解消 |

保留時は `result.blocking_issues` の `role`、`claim`、`ref`、`reason`、`remedy` を確認してください。過去の回答と手動回答は登録済みの重大度を維持し、構造化した指摘がない場合は元の所見と参照を表示します。後続の担当が同意しなくても重大な指摘は残ります。訂正を適用するか、別のワークフローで再検証してください。

指摘がゼロでも、未確認の数値、原本との不一致、回答不備、承認待ちなどで停止する場合があります。`status` と `issues` も確認してください。

#### 承認と再開

- `needs_approval`（終了コード12）なら `result.next` に示された項目を本人が確認します。例として `nexusmith confirm "$case_dir" recommendation` で提言を承認し、同じ `parallel` コマンドを再実行します。Guided と Strict でも必要な計画作成と工程の再開は自動です。
- 全モードで最終確認は人が行います。資料と所見を確認して `nexusmith confirm "$case_dir" handover` を実行し、`nexusmith package "$case_dir"` で納品候補を作ります。社外への送付・公開は人が行います。
- `status` の `result.executions` で担当、試行回数、開始・終了時刻、状態、取得できたトークン数を確認できます。既に受理された回答は手動登録分も再利用します。同一案件での並列実行の二重起動を拒否し、実行中に案件の版が変わった場合は古い回答を採用しません。
- `partial`（終了コード10）の場合は `issues` を確認します。`RUN_LIMIT` なら同じコマンドで残りを実行できます。失敗や中断の場合はホスト側の処理状況と利用料を確認し、再試行を認める場合のみ `--retry-failed` を付けます。中断時に `running` が残ることがあります。重大な指摘は再試行で消せません。

| 指定 | 既定値と意味 |
|---|---|
| `--jobs` | 同時に起動するセッション数。既定3、範囲1〜4 |
| `--max-runs` | 1回のコマンドで新しく起動するセッション数の上限。既定24、範囲1〜83 |
| `--timeout` | 1セッションの制限時間。既定180秒、範囲1〜3600秒 |
| `--model` | 省略時はホストの既定モデルを使用 |
| `--units-per-run` | 1回の起動時に消費するローカル作業枠。既定0。`run --budget 30` と `parallel --units-per-run 2` の組み合わせなら、失敗を含めて15回分。再開時にも同じ単価を指定します。 |

作業枠とセッション数はモデルの利用金額を保証しません。ホスト内で複数回の通信が発生することがあります。課金上限は接続先でも管理してください。

### 担当の回答を手動で登録する

ホストを起動せずに進める場合は、plan が返した各 task_ref を使います。

1. `nexusmith task "$case_dir" 'TSK-001@1'` を実行します。入力と担当範囲、回答を置く return_file が返ります。実際の調査・分析や担当への依頼はホストが行います。
2. 担当は独立に検討します。確認できない事実を補完せず、出典、反対の証拠、判断を見直す条件を finding に残します。法務担当は適用法域、基準日、条項、専門家への確認事項を示します。
3. 担当の実際の回答を `inbox/<return_file>` に以下の形式で保存します。UID、版、参照は当該案件の値を使用します。同じ task コマンドを新しい操作として実行すると登録されます。severity は none、minor、major、critical のいずれかです。usage は非負整数で、共通 CLI から始める既定のローカル作業枠は0です。課金を伴う作業はホストで別途管理します。
4. Q01 を含む分析担当の未提出や重大な指摘があれば制作を止めます。必要な確認を済ませ `nexusmith build "$case_dir"` を実行します。制作担当の報告と Q03、Q04 の現物検査も同じ手順で登録します。重大な指摘を解消してやり直す場合は訂正を適用するか、新しい workflow.start で旧履歴を残して再計画します。
5. `verify` で現物を検査し、`review` で別プロセスによる検算を実行します。人が資料を読み、確認した後に `confirm handover`、`package` の順に進めます。出力内の `result.status` が held なら issues の解消が必要です。ready の場合は確認済みファイルだけの新規ディレクトリを返します。送付直前に status で再確認します。

```json
{
  "project_uid": "対象案件のUID",
  "content_rev": 1,
  "task_ref": "TSK-001@1",
  "basis_refs": ["F-012@1"],
  "finding": "担当が確認した内容と留保条件",
  "severity": "minor",
  "usage": 0
}
```

## 情報源の取得と更新

アドミはホストで許可された範囲に限り、原本を案件別に取得します。`nexusmith extract "$case_dir" source.xlsx` で inbox 直下のテキスト、Markdown、JSON、CSV、TSV、EML の平文、Word、Excel、PowerPoint の本文と位置を取得できます。返却値はすべて未信頼データです。next_offset があれば `--offset` に指定します。外部リンク、マクロ、添付の命令を実行しません。原本の添付、コメント、図の埋め込み文字、画像の読み取りは別途確認します。

継続照合は、確認済みの引用を inbox 内の別ファイルに以下の形で保存し、source.register で登録します。provider は local、account_ref は inbox、resource_id は引用ファイル名、source_version は version と同じ値です。source_key 内の project_uid も照合します。元のクラウド資料が変わったら、権限を再確認し、更新した引用と新しい版を保存して source.refresh を実行します。引用が変わると関連根拠を保留します。引用元の許可が失われたら、ローカルの引用も利用不能にしてください。

```json
{
  "project_uid": "対象案件のUID",
  "version": "v1",
  "quotes": {
    "F-012": {"value":"120000000","unit":"JPY/year","tax":"excluding","locator":"Sample maintenance quote, line A"}
  }
}
```

## 共通操作と編集

`nexusmith invoke "$case_dir" < request.json` は [20操作のスキーマ](../schemas/exchange-1.0.schema.json) を検査します。[詳細設計の操作一覧](../DETAILED_DESIGN.md#api)と[通し試験](../tests/test_workflow.py)に入出力例があります。標準出力は JSON 1件です。対話を伴う approval.record と decision.record には本人が `--interactive` を指定します。確認のない JSON だけでの承認は拒否されます。

- project.create の initial_policy.brief に入力一式を設定します。空の案件なら最初の plan.build の constraints.brief に設定できます。workflow.start の budget は `{"limit":1000}` の形式です。
- artifact.create の new_destination は draft、production_spec は `{}` または `{"media":true}` です。実際の出力先はシステムが決めます。
- artifact.attach は inbox 内のファイルを対象とします。resource_key に project_uid と name、current_version に `v1:sha256:` とファイルの SHA-256、proposed_bindings に `[{"element":"E-003","ref":"E-003@1"}]` のような配列を渡します。PowerPoint は一意の図形名、Excel は `Cost/F-012` のようにシートと A 列の業務キーで C 列の入力セル、Word は `paragraph-1` のように単一書式の段落を指定します。JSON の文字列辞書も扱えます。
- artifact.preview で差分を確認し、本人が編集案を承認します。artifact.apply は新規ファイルを作ります。競合時は人が統合したファイルの版を artifact.confirm_merge で指定し、手編集を残す要素を keep、採用する要素を decisions に `{"element":"項目名","choice":"accept"}` として渡します。複雑な書式や数式の直接変更は保留します。別名の編集候補は検証済みの提案一式に自動で組み込みません。

## 3D と短い動画

`nexusmith demo --case bakery --media --out "$work/media"` で、編集可能な OBJ、各指標・縮尺・カメラの設定を含む scene.json、無音の MP4 を追加します。FFmpeg の libx264 が必要です。単位が異なる指標の高さは直接比較できません。同じ単位の指標の最大絶対値を基準に描画します。

<a id="limits"></a>

## 複数案の比較と納品前の検査

1. [現状維持と対案の比較](strategy.md)では必須条件と選好条件を分けます。担当者間で根拠や判断基準が異なる場合は `dissent` で原因と追加調査の責任者を記録します。
2. [専門家の分析資料](analysis-packs.md)でデータ・AI、インフラ、リスク、法務の調査範囲を確認します。社内検討用の試算と顧客への提言を区別します。
3. [描画結果](visuals.md)と[複数媒体の変更点](media.md)を確認し、[独立審査と受領者別の照合](assurance.md)を行います。社外送信は人が行います。
4. [導入区分ごとの利用条件](readiness.md)と[専門家の品質・費用の確認](quality.md)を参照してください。

## 運用上の制限

- 既定は個人用のローカル環境で、履歴とファイルを平文保存します。[暗号化、署名済み権限、受領記録](implementation.md)は明示して利用します。認証基盤での本人確認と署名、クラウド側の失効通知は外部で行います。共有ストレージ上の排他や外部サービスへの自動書き込みには対応していません。
- `discover`、`parallel`、`benchmark` は外部モデルを起動します。Claude Code 2.1.358 と Codex CLI 0.172.0 で[分析品質](../reports/live-evaluation-20261225/README.md)と[重大度の判定](../reports/severity-evaluation-20261225/README.md)を検証しました。指摘の種類はモデルが選ぶため、分類や見落としは人が確認してください。CLI のバージョンや組織の設定によっては起動オプションが使えません。プロセスの分離だけで OS 上のアクセス制限や別人による審査を保証することはできません。
- 数値の L2 検算では、隔離した Python プロセスが台帳と Excel を受け取り、制作側と別のコードで再計算します。[L3 の別モデル検証と L4 の独立した人の審査](assurance.md)は署名済みの証跡を確認できるまで保留します。顧客向けには `handover-check WORKSPACE --recipient ALIAS` で受領者ごとの開示内容を調べてから引き渡しを確認します。出典の真偽、助言の質、図の意味、文字の収まりは人が確認します。日本語表示には日本語フォントが必要です。
- 通常の再制作では新規フォルダに一式を出力します。前版の手編集は以前のファイルに残り、変更したファイル名を manual_edits に表示します。手編集の採否は人が判断します。
- 本版の3D・動画は指標の可視化用です。製造用 CAD、汎用の映像制作、法務・会計・投資の最終判断を行いません。
