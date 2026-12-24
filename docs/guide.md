# nexusmith 利用ガイド

[README の手順](../README.md)で導入した後、リポジトリのルートで `source .venv/bin/activate` を実行すると、以下の `nexusmith` コマンドを使えます。プラグイン内では `sh scripts/nexusmith setup` で用意した環境を使います。Python を指定する場合は `NEXUSMITH_PYTHON=python3.11` を setup と実行の両方で指定します。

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

## 担当の選定と回答

`nexusmith roles` で [83役](../nexusmith/roles.json) の問いと確認点を検索できます。`nexusmith roles aws azure gcp oci onprem finops devsecops ux roadmap research admin` のように絞り込めます。Scalar を扱う場合は `scalar` を指定して、データ戦略、製品を使わない構成と製品案の担当を分けます。

| モード | 進め方 |
|---|---|
| Auto | run または demo で社内検討用の下書きまで生成。納品候補に進めるときは plan と担当確認を実行 |
| Guided | 既定。問いを confirm question で確認し、分析・反証の後に confirm recommendation、検証後に confirm handover を実行 |
| Strict | 問いの確認後に resume で開始。plan 後に confirm plan、制作前に confirm recommendation と confirm production、検証前に confirm review、最後に confirm handover を実行 |

表中の confirm は `nexusmith confirm "$case_dir" question` のように案件パスを付けます。担当の依頼と回答の登録には、plan が返した各 task_ref を使います。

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

## 運用上の制限

- 単一利用者のローカル環境を対象にしています。SQLite とファイル権限に依存します。組織の本人認証、クラウド側の失効通知、共有ストレージ上の排他、外部サービスへの自動書き込みには接続していません。操作履歴はローカルに平文で保存されます。
- 役割定義と作業票はホストが使います。CLI 自身が有料モデルを呼び出すことはありません。回答の作成者や担当の独立性を組織の認証情報で保証する機能はありません。
- 数値の L2 検算は、隔離した Python プロセスが台帳と Excel だけを受け取り、制作側と別のコードで再計算します。L3、L4 の指定は未達として保留します。出典の真偽、助言の質、図の意味、文字の収まり、表示環境ごとの違いは人が確認します。日本語表示には日本語フォントが必要です。
- 通常の再制作では新規フォルダに一式を出力します。前版の手編集は以前のファイルに残り、変更したファイル名を manual_edits に表示します。手編集の採否は人が判断します。
- 本版の3D・動画は指標の可視化用です。製造用 CAD、汎用の映像制作、法務・会計・投資の最終判断を行いません。
