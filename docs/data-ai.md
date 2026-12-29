# データ戦略と AI 活用の評価

データ戦略（[#72](https://github.com/wfukatsu/nexusmith/issues/72)）と AI 活用（[#73](https://github.com/wfukatsu/nexusmith/issues/73)）の採否を、入力した資料だけから判定する計算処理です。実装は [`nexusmith/data_strategy.py`](../nexusmith/data_strategy.py) と [`nexusmith/ai_strategy.py`](../nexusmith/ai_strategy.py)、試験は [`tests/test_data_ai.py`](../tests/test_data_ai.py) にあります。

どちらのモジュールも次の2関数を持ちます。ファイルの読み書き、外部サービスの呼び出し、入力の書き換えは行いません。

| 関数 | 内容 |
| --- | --- |
| `example()` | 架空企業の入力例を返します。製品の版、仕様書、請求書、工数はすべて試験用の作り物です。 |
| `analyze(data)` | 入力を検証して判定結果を返します。入力が不正なら `nexusmith.brief.Problem` を送出します。 |

```python
from nexusmith import data_strategy

result = data_strategy.analyze(data_strategy.example())
result["status"]    # "ok" または "held"
result["summary"]   # 英語の結論1文
```

## 共通の出力

| キー | 内容 |
| --- | --- |
| `status` | `ok` は判定が確定した状態、`held` は資料不足や条件未達で保留した状態です。 |
| `summary` | 結論を表す英語の短文です。 |
| `tables` | `name`（31文字以内のシート名）、`headers`、`rows` の一覧です。セルは文字列か整数です。 |
| `findings` | 保留理由、未確認の項目、各案の判定理由です。 |

金額や比率は文字列で渡し、`Fraction` で計算します。出力の機械可読な値は丸めません。有限小数で書けない値は `200000/3` のように分数で返します。表のセルだけ四捨五入します（金額は小数2桁、比率は4桁）。判定には丸める前の値を使います。

数値は `"0.95"` のような10進文字列で、有効数字15桁までです。`null` は「不明」を表し、ゼロとしては扱いません。

## データ戦略（`data_strategy`）

### 入力

| キー | 内容 |
| --- | --- |
| `company`, `currency` | 企業名と3文字の通貨コードです。 |
| `roles` | `proposer`（提案担当）と `evaluator`（適合性の評価担当）です。同じ名前は受け付けません。 |
| `assets` | データ資産です。`id`、`name` のほか、`store`、`owner`、`purpose`、`quality_issues`、`consistency`（`strict` / `eventual`）、`freshness_seconds`、`retention_years` を持ちます。 |
| `requirements` | 業務要件です。全案を同じ要件で評価します。 |
| `flows` | 資産間のデータの流れです。`source`、`target`、`data`、`mode`（`sync` / `async` / `batch`）を持ちます。 |
| `options` | 比較する案です。`kind` は `status_quo`（現状維持）、`scalar`（Scalar 製品を使う案）、`non_scalar`（使わない案）で、3種類すべてが必要です。 |
| `poc` | PoC の上限です。`max_weeks`、`max_cost`、追加の中止条件 `stop` を持ちます。 |

資産の `id` と `name` 以外の欄は `null` にできます。`null` の欄は未確認として `unconfirmed` と `Assets` 表の `UNCONFIRMED` に出力し、事実と区別します。`quality_issues` の空リストは「課題なしと確認済み」を表します。

要件は次の形です。

```json
{"id": "R1", "text": "An order and its stock reservation commit or fail together",
 "fact": "consistency", "assets": ["orders", "stock"], "mandatory": true, "weight": 3,
 "check": {"capability": "atomic_commit_postgresql_mysql"}}
```

- `check` は `{"capability": 名前}`（機能の有無）か `{"metric": 名前, "max": 上限}`（測定値が上限以下）のどちらかです。
- `fact` は要件の根拠にする資産の欄です（`consistency`、`freshness_seconds`、`retention_years`）。必須要件が参照する資産でこの欄が未確認なら、判定を保留します。
- `weight`（1〜5）は必須でない要件の重みです。

各案は `version`（評価する版）と、版ごとの `specs` を持ちます。`specs[版]` には `sources`（資料）、`constraints`（制約）、`capabilities`、`metrics` を書きます。`capabilities` と `metrics` の各項目は、根拠にした資料の `id` を `source` で指します。現状維持以外の案には、統合部品 `integration.component`、その運用責任者 `operator`、移行手順 `migration` が必要です。`migration` の各段階は対象資産、完了条件 `exit`、切り戻し `rollback` を持ち、全体で要件が参照するすべての資産を含めます。

### 判定の前提

1. 要件ごとの適合は、評価する版の `specs` だけで決めます。`primary` が `true` で、`version` が評価する版と一致する資料を指す項目だけを根拠にします。それ以外は `unknown`（未判定）です。
2. 必須要件を1つでも満たさない案は `rejected`、不適合はないが未判定が残る案は `undetermined`、すべて満たす案は `eligible` です。
3. `eligible` の案から月額費用が最も低い案を選びます。同額なら、満たした任意要件の重みの合計が大きい案を選びます。適合が価格より先です。
4. 次のどれかに当たると `held` とし、案を選びません。

| 保留コード | 状況 |
| --- | --- |
| `NO_SPEC_FOR_VERSION` | 評価する版の仕様が入力にない |
| `NO_PRIMARY_SOURCE_FOR_VERSION` | 根拠が一次資料でない、または別の版の資料である |
| `NOT_DOCUMENTED` | 必須要件に対応する記載がない |
| `UNCONFIRMED_REQUIREMENT_BASIS` | 必須要件の根拠にした資産の欄が未確認 |
| `COST_UNKNOWN` | 適合する案の月額費用が不明 |
| `NO_ELIGIBLE_OPTION` | すべての案が必須要件を満たさない |
| `TIED_OPTIONS` | 費用と重みの合計が同じで順位が決まらない |

未判定の案が1つでも残ると保留します。その案が最良になる可能性を排除できないためです。

### 出力

| キー | 内容 |
| --- | --- |
| `decision` | 選んだ案 `selected` と、Scalar 製品の採否 `scalar`（`adopt` / `reject` / `hold`）です。 |
| `options`, `evaluations` | 案ごとの判定と、案×要件の適合結果です。資料、制約、提案担当、評価担当を含みます。 |
| `holds`, `unconfirmed` | 保留理由と未確認の欄です。 |
| `integration` | 選んだ案の統合方針、統合部品、運用責任者、制約です。Markdown と Excel の `Integration` 表には採用案、方針、部品、運用責任者が入ります。採用保留時はデータ行を空にし、各案の制約は `Constraints` 表で確認できます。 |
| `diagram` | データの流れと責任分界の図です。`source` は Mermaid の `flowchart` で、そのまま編集できます。同じ内容を `nodes`、`edges`、`boundaries` でも返します。 |
| `migration` | 選んだ案の段階的な移行手順です。 |
| `poc` | PoC の合格条件 `pass` と中止条件 `stop` です。 |

図は責任者ごとに枠を分けます。責任者が未確認の資産は `UNCONFIRMED` の枠に入ります。選んだ案に統合部品がある場合、同じ要件が両端の資産を参照する流れは統合部品を経由させます。

PoC の合格条件は、選んだ版で必須要件を実証することです。中止条件は、必須要件を実証できない、期間か費用が上限を超える、評価中に製品の版が変わる、の3つと入力の `stop` です。現状維持を選んだ場合と保留した場合は、`migration` が空、`poc` が `null` になります。

### 入力例の結果と逆転する例

`example()` は架空の部品メーカーです。受注（PostgreSQL）と在庫（MySQL）を同時に確定する要件 R1 が必須で、ScalarDB 3.16 の案を選びます。

| 変更 | 結果 |
| --- | --- |
| 変更なし | `scalar` を選択、Scalar 製品は `adopt` |
| R1 を必須から外し、両資産の整合性を `eventual` にする | 最も安い現状維持を選択、Scalar 製品は `reject` |
| Scalar 製品の版を `3.17`（作り物の仕様で対象の組み合わせに非対応）にする | `non_scalar` を選択、Scalar 製品は `reject` |
| 版を仕様のない `3.18` にする、または資料の `primary` を `false` にする | `held` |

## AI 活用（`ai_strategy`）

### 入力

| キー | 内容 |
| --- | --- |
| `currency`, `period` | 通貨コードと集計期間の名前です。 |
| `hourly_rate` | 人の作業1時間の単価 `amount` と根拠 `basis` です。不明にはできません。 |
| `cases` | 評価する題材です。`kind` は `business`（業務支援）か `development`（開発支援）です。 |

各題材は、評価対象 `target`、評価用データの名前 `evaluation_set`、AI に渡す入力の区分 `input_classes`、成功条件 `success`（`min_accuracy`、`max_cost_per_request`）を持ちます。`options` は `current`（現行作業）、`non_ai`（AI を使わない改善）、`ai`（AI 支援）を1つずつ並べます。3案は同じ依頼件数、同じ評価件数でなければ受け付けません（`WORKLOAD_MISMATCH`）。

各案の欄は次のとおりです。

| 欄 | 内容 |
| --- | --- |
| `evidence` | `measured`（実測）か `estimated`（見積もり）です。 |
| `claimed_reduction` | 提供元や計画書が主張する削減率です。`null` にできます。 |
| `counts` | `requests`（依頼）、`executions`（実行）、`retries`（再試行）、`corrections`（人による訂正）、`human_fallbacks`（人による代替）の件数です。 |
| `quality` | `evaluated`（評価件数）と `correct`（正答件数）です。未実測なら両方 `null` にします。 |
| `costs` | 下表の6項目です。各項目は `amount` と根拠 `basis` を持ちます。根拠は必須です。 |
| `rollout` | AI 支援の案だけに必要な導入計画です。ほかの案では `null` にします。 |

| 費用項目 | 掛ける件数 | 集計先 |
| --- | --- | --- |
| `model_fee_per_run` | 実行＋再試行 | `model`（モデル利用料） |
| `work_minutes_per_execution` | 実行 | `work`（作業工数） |
| `review_minutes_per_execution` | 実行 | `review`（確認工数） |
| `correction_minutes_per_correction` | 訂正 | `correction`（訂正工数） |
| `fallback_minutes_per_fallback`, `failure_cost_per_fallback` | 人による代替 | `failure`（失敗時の費用） |

分単位の項目は `hourly_rate` で金額に換算します。`amount` が `null` の項目は不明として扱い、その集計先、合計、1依頼あたりの費用をすべて `null` にします。ゼロにはしません。モデルを使わない案では、利用料に `"0"` と根拠を明記します。

導入計画は次の5欄です。1つでも欠けると `INVALID_ROLLOUT` で拒否します。

| 欄 | 内容 |
| --- | --- |
| `allowed_inputs` | AI に渡してよい入力の区分です。未確認なら `null` にします。 |
| `stop` | `wrong_answer`（誤回答）と `confidential_input`（機密情報の混入）での停止手順です。 |
| `review_owner` | レビュー責任者です。 |
| `rollback` | 切り戻し方法です。 |
| `gates` | 開発支援では必須、業務支援では `null` です。 |

`gates` は生成コードの通過条件です。必要な承認数 `review_approvals`（1以上）、必要なテスト合格率 `test_pass_rate`、実績の `generated_changes`、`reviewed_changes`、`tests_total`、`tests_passed` を持ちます。生成した変更がすべてレビュー済みで、テスト合格率が条件以上のときに通過です。

### 判定の前提

1. 正答率は `correct / evaluated`、1依頼あたりの費用は費用の合計を `requests` で割った値です。
2. どの案も同じ成功条件で判定します。AI 支援の案には、入力の開示可否と生成コードの通過条件を加えます。
3. 条件を満たす案から1依頼あたりの費用が最も低い案を推奨します。同額なら変更の小さい順（現行、AI を使わない改善、AI 支援）に選びます。
4. AI 支援の案が次のどれかに当たると、その題材の AI 導入を保留し、全体の `status` を `held` にします。

| 保留コード | 状況 |
| --- | --- |
| `ACCURACY_BELOW_TARGET`, `ACCURACY_UNMEASURED` | 正答率が条件未満、または未実測 |
| `COST_OVER_LIMIT`, `COST_UNKNOWN` | 費用が上限超過、または単価が不明 |
| `NOT_MEASURED` | 実測ではなく見積もりである |
| `DISCLOSURE_NOT_PERMITTED`, `DISCLOSURE_UNCONFIRMED` | 題材の入力に許可外の区分がある、または許可範囲が未確認 |
| `CODE_REVIEW_GATE_FAILED`, `CODE_TEST_GATE_FAILED`, `CODE_GATE_UNMEASURED` | 生成コードが通過条件を満たさない、または実績がない |

AI 支援の案が条件を満たしても、ほかの案のほうが安ければ `not_selected` とし、保留にはしません。

### 削減率の扱い

削減率は、現行作業に対する1依頼あたり費用の差の割合です。現行作業と対象の案がどちらも `measured` のときだけ `reduction.measured` に入れます。どちらかが見積もりなら `reduction.projected` に入れ、`measured` は `null` のままにします。`claimed_reduction` は `reduction.claimed_unverified` にそのまま写し、実績としては扱いません。

### 出力

| キー | 内容 |
| --- | --- |
| `decisions` | 題材ごとの評価対象、成功条件、推奨案、AI 導入の判定（`adopt` / `hold` / `not_selected`）と保留理由です。 |
| `options` | 案ごとの件数、人が介入しなかった件数 `unassisted`、正答率、費用の内訳、不明な単価、削減率、判定理由です。 |
| `rollout` | AI 支援の導入計画です。許可外の入力 `blocked_inputs` と生成コードの判定 `code_gate` を含みます。 |

表は `Decisions`、`Options`、`Counts`、`Costs`、`Cost basis`、`Reductions`、`Rollout` の7枚です。

### 受入試験と並行試験を判断に含める

`cases[]` に任意の `trial` を追加すると、AI 案の採否に次の条件を加えます。省略時は従来どおり費用・品質などの比較だけを行い、並行試験の安全性は判定しません。

- `criteria` に必須の受入項目を列挙します。`results` は項目名をキーにし、各行に `kind`（`build` または `acceptance`）、`passed`（真・偽・未確認の null）、`evaluation_set`、証跡 `ref` を記録します。ビルド成功で機能や切り戻しの合格を代用できません。
- `effects` では本番の書き込み `writes`、業務の実行依頼 `dispatch`、通知 `notifications` を分け、各行に遮断の確認 `blocked`、実際に観測した本番への影響件数 `live_events`、`evaluation_set`、`ref` を記録します。事前に遮断を確認し、実行後の件数がゼロであることを照合します。未計測は null とします。
- 案件と異なる評価版、記録の欠落、未確認や失敗があれば AI 案を保留し、条件を満たす別案を比較します。`options[].trial_checks` と「Trial checks」表に判定と出典を残します。原典の真正性や試験範囲の十分性は担当者が照合します。

「Fee limits」表と `decisions[].fee_limits` では、再試行を含む実行回数とモデル以外の費用を固定し、1実行あたりの単価だけを変えます。予算内に収まる上限 `budget_at_most` は同額を含みます。適格な代替案より安くなる境界 `cheaper_below` は同額を含みません。回数がゼロまたは他の費用が不明なら両方を未確定にします。境界が負なら非負の単価では条件を満たせません。単価が不明でも境界を試算できる場合がありますが、導入の保留は解除しません。

## 不正な入力

キーの過不足、型の違い、範囲外の値は `Problem` で拒否します。`code` は `INVALID_ROLES`、`INVALID_MIGRATION`、`INVALID_COUNTS`、`INVALID_ROLLOUT`、`INVALID_GATES` のように対象を表す固定の文字列で、入力の値は含みません。想定外の失敗は `INVALID_DATA_STRATEGY` または `INVALID_AI_STRATEGY` にまとめます。

## 制約

- 製品の機能や価格を調べる処理は含みません。入力の `specs` と `costs` に書いた内容だけで判定します。資料の内容が正しいかどうかは人が確認してください。
- 資料の `primary` と `version` は入力の申告です。原本との照合は行いません。
- 図は Mermaid の文字列です。draw.io などへの変換は `nodes` と `edges` を使う側で行います。
- データ戦略の移行手順と統合方針は、入力の内容を検証して選んだ案の分を返します。自動では作りません。
- AI 活用は1題材につき3案の比較です。同じ種類の案を複数並べる比較には対応していません。
- コマンド、Markdown、Excel への出力はこのモジュールの対象外です。
