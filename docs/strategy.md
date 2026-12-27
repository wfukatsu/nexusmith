# 複数の制約で刷新案を比較する

架空例では5年間の総費用、旧環境を廃止できる月、可用性が判断軸です。現状維持は3億円で最安ですが、可用性が99.50%で必須の99.90%を満たしません。段階移行案は3億9,400万円、全面刷新案は4億3,000万円です。期限内に廃止できる前提で、選好条件に基づく第一候補は段階移行案です。

```sh
nexusmith strategy nexusmith/examples/modernization.json --out ./plan-v1
nexusmith strategy-check ./plan-v1
nexusmith run ./plan-v1/brief.json --customer fictional --project synthetic-modernization \
  --mode Guided --audience internal --out ./project
```

出力先には未作成のディレクトリを使います。分析用フォルダには原典の抜粋と社内向け資料が含まれます。検算に合格しても人の承認待ちです。外部サービスへの接続や資料の共有は行いません。

`brief.json` の `strategy_comparison` は専門家が比較を検算するための参照表です。見出しに使う指標は選定案の3項目に絞り、専門家には現状維持を含む全候補の費用、廃止月、可用性、各制約の上限・下限、重み、尺度を版付きの台帳参照で渡します。必須条件を満たさない案には点数を付けません。分析担当は他の担当者の回答を見ずに、計算された順位を検査します。

見積、前提、評価基準を直すときは元の戦略入力を訂正し、`strategy` で再計算してください。出力済みの台帳だけを変更すると `STALE_STRATEGY_COMPARISON` で停止します。この対応より前のファイルに参照表がない場合も、元の戦略入力から再生成してください。

スライド、文書、分析、想定問答では、各案について費用、月数、可用性と判定を並べます。必須条件を満たす案には評価点を、満たさない案には該当する条件を示します。スライドの棒の長さは全候補に共通の尺度で総費用を表します。選定の優先順位は適格な案の評価点で決まります。

| 確認事項 | ファイル |
| --- | --- |
| どの案をどの条件で採るか | `decision.md`、`faq.md`、`strategy.xlsx` の Decision、Criteria、Sensitivity |
| 条件や金額の出典と版 | `source.json` の facts、試算表の Facts |
| 構成、リスク、対応施策の関係 | `as-is.drawio`、`target.drawio`、`risk.md`、試算表の Risk |
| 廃止時期、担当、年度別費用、要員、停止条件 | `roadmap.drawio`、試算表の Plan、Budget |
| 質問先、商談準備 | `sales.md`、`faq.md` |
| 再検算用の計算結果、影響範囲、ファイルの照合 | `assessment.json`、`impact.json`、`manifest.json` |

## 根拠と判定

[入力例](../nexusmith/examples/modernization.json)は `nexusmith/strategy@1` です。事実は `F-`、仮定は `AS-` で始まる参照で指定し、数値、単位、名称、出典、版を付けます。金額は整数の円、期間は月、可用性はベーシスポイントです。99.90% は 9990 と書きます。数値は十進文字列、未確認値は `null` です。

各判断軸の `limit` は必須条件です。`weight` と `scale` は選好条件で、決定者と理由を記録します。費用と期間は上限以下、可用性は下限以上で適合します。適合案だけを「可用性の重み × 可用性 ÷ 基準量 − 費用の重み × 費用 ÷ 基準量 − 期間の重み × 期間 ÷ 基準量」の大きい順に並べます。各基準量は対応する判断軸の `scale` です。比較には有理数を使います。点数の絶対値に業務上の意味はありません。

- `failed` は既知の必須条件違反です。点数は付きません。
- `unknown` は選定に必要な値や技術所見が未確認の状態です。工程計算に必要な期間、費用、要員が未設定なら該当入力の確認を求めて停止します。
- `incomparable` は期間、費用範囲、税区分のいずれかが異なる状態です。
- `tie` は首位が同点、`none` は適合案なしです。

未確定の選定から提案用の `brief.json` は作りません。選定済みの場合は、採用候補の費用計算と必須条件を既存の台帳形式へ変換します。案ごとの点数や比較根拠は分析用フォルダに保管します。承認前に両方を確認してください。

## 技術報告書から影響を追う

nexus-architect の公開サンプル [domain-event-catalog.json](https://github.com/wfukatsu/nexus-architect/blob/4138562049c353919207d7ec32bdf67f3cbd98b1/samples/ec-monolith/expected-reports/03_design/domain-event-catalog.json) の設計用イベントカタログを確認しました。対象版の実ファイルは16イベントで、Ordering と Inventory が相互に依存します。設計上の関係から稼働状況や障害発生を推定で断定しません。双方の製品が保証する共通仕様は未合意です。

| カタログまたは申告項目 | 読み替え |
| --- | --- |
| `schema_version` | 対応する構造は整数の 1。原本改訂番号は別管理 |
| `contexts`、`publisher.bounded_context`、`consumers[].bounded_context` | 許可した分析範囲に限定した構成要素と、発行側から購読側への依存 |
| `events[i].name` とイベントのダイジェスト | 所見との対応と改訂検出。原本位置は `/events/i` |
| `scope`、`version` | イベントの公開範囲とイベント自体の版。外部開示の許可や報告書の版には流用しない |
| `architecture.source`、`revision`、`allowed_contexts`、`approved`、`disclosure` | 受領側が記録した原本名、版、許可範囲、利用許可、開示条件。現在は承認済みの社内用に限定 |
| `findings`、`unassessed` | 所見の検証状態、業務リスクの仮説、対応案、責任者、施策 ID、未分析範囲 |

カタログは入力に埋め込むか、承認済み原本の `nexusmith.brief.digest` によるデコード済み JSON のダイジェストを `architecture.catalog_digest` に記録し、`--catalog domain-event-catalog.json` を付けます。接続できない場合は `method` を `report` とし、許可済み報告書の該当部分を同じ構造で転記して未分析範囲も明示します。分析済みとみなせない所見には `pending` を使います。報告書から撤回された所見には `withdrawn` を付け、元の所見との対応を残してください。既存の UX 評価 v1 取り込みと、通常の提案作成は独立して使えます。

## 前提を訂正する

原本の変更は入力 JSON に反映し、変更した根拠の `revision` を進めます。例えば全面刷新の新見積は `F-015` の値を `"380000000"`、移行遅延は `AS-028` を `"15"` にしてそれぞれ版を 2 にします。

```sh
nexusmith strategy revised.json --previous ./plan-v1 --out ./plan-v2
nexusmith strategy-check ./plan-v2
```

先行施策の終了翌月から後続施策を開始します。固定費は各施策の実施月数で均等に配賦し、同時稼働の月別要員の最大値を年度別に集計します。二重運用費は移行開始月から旧環境の廃止月まで両端を含めて計上します。工程が循環するときは計算を停止し、人員、予算、60か月の超過を再確認の対象にします。

`impact.json` は変更した根拠、影響を受ける施策と資料、提言の再確認要否、以前のファイルの手編集を記録します。選定と順位が変わらず、次点の見積だけが少額変わった場合、提言の再確認を求めません。旧版の手編集は元のファイルに残り、新版への手動反映が必要なときは `manual_review` に列挙します。別案件の前版や同一版の内容差し替えは受け付けません。表計算ソフト内の編集で確認状態は更新されないため、正本を訂正して再生成します。別に作成した Guided 案件に対して旧承認を移しません。

## 専門家の見解が割れたとき

`nexusmith dissent ./project` で、同じ案件に登録された独立分析、タスク番号、実行番号、根拠の版、論点を参照します。統括は見解の元になった条件を分類して、制作前に案件の `inbox` へ記録を置きます。下の番号は例です。実際の表示に置き換えてください。

```json
{
  "project_uid": "replace-with-current-project-uid",
  "content_rev": 1,
  "id": "DS-001",
  "action": "open",
  "disclosure": "internal",
  "severity": "major",
  "owner": "CFO",
  "needed": "Reconcile the five-year total with incremental expenditure.",
  "max_checks": 1,
  "budget": 2,
  "claims": [
    {"task": "TSK-001@1", "run": "RUN-001@1", "dimensions": {"scope": "total", "period": "5 years", "unit": "JPY", "assumption": "fixed", "criterion": "budget"}},
    {"task": "TSK-002@1", "run": "RUN-002@1", "dimensions": {"scope": "incremental", "period": "5 years", "unit": "JPY", "assumption": "fixed", "criterion": "budget"}}
  ]
}
```

```sh
nexusmith dissent ./project --record open.json
```

主張、担当、反例、出典の版は保存済みの分析から読み取ります。対象範囲・単位の相違は再計算、時点・仮定の相違は許可済み根拠の再調査、判断基準の相違や原因不明は人への確認に振り分けます。追加記録では `project_uid`、`content_rev`、`id`、`disclosure` を共通にして次の項目を指定します。

| 操作 | 追加する値 |
| --- | --- |
| `action = check` | `units` に使用する案件内予算、`refs` に版付き根拠の配列。再計算は計算行を含められ、再調査は登録済みの事実・仮定に限定 |
| `action = resolve` | `dispositions` に各実行番号と `accept` または `reject`、`reason` に採否の理由、`uncertainty` に残る不確実性。人への質問を選んだ場合は回答を理由に明記 |

各記録を別名で保存し、同じ `--record` 操作で反映します。再調査は上限3回で、案件残高・個別予算・開示範囲を先に確認します。同じ記録の再投入は再課金しません。統括と反証担当に論点を引き継ぎ、重大な未解決事項がある間は制作を止めます。原本や担当が変わった場合は `rebind` で示された番号に現行の独立分析を結び直します。既存の反証・検証で検出した重大指摘は別途解消してください。

### 実モデルで見解の違いを分類した結果

Claude Code と Codex に、架空の対立する見解を2組ずつ提示しました。各組について両ホストへ同じ入力を渡し、ツールの利用を無効にした独立セッションで1回ずつ、計4回実行しました。両ホストとも総額と増分の混同を再計算に、同じ評価基準と同じ金額から異なる案を推した事例を人への確認に振り分けました。後者では優先順位を決める追加条件がありません。

| 照合項目 | 結果 |
| --- | --- |
| 見解の対象範囲、相違の原因、次の行動が事前の正解表と一致 | 4件中4件 |
| 回答を論点管理に入力した際の振り分けが正解表と一致 | 4件中4件 |
| 総額と増分の計算が一致し、引用が提示した版付き参照の範囲内 | 4件中4件 |
| 未解決の重大論点があるため制作を停止 | 4件中4件 |
| 再計算の同一記録を再投入しても検査回数が増えない | 対象2件中2件 |

再現する場合は、リポジトリのルートから次のコマンドを実行します。既に認証済みの両ホストで外部モデルを呼び出すため、利用料金が発生し得ます。出力先には未作成のディレクトリを指定してください。

```sh
mkdir -p -m 700 .nexusmith/roadmap-63
python -m tests.dissent_live --live --out .nexusmith/roadmap-63/dissent-repeat
```

使用する資料は試験コードに固定した架空の記述だけです。回答原文と使用量は Git 管理外の所有者専用領域に保存します。試験は、既に対立が判明した見解の分類と次の行動を対象にしています。自由記述からの対立の自動発見、実案件での精度、ホスト間の優劣は判定していません。論点の解消や承認は行っていません。

関連する操作は[架空案件の統合試験](modernization-pilot.md)と[独立審査と納品前の検査](assurance.md)を参照してください。
