# インフラ TCO・FinOps 比較およびセキュリティ・リスク評価エンジン

本ドキュメントは、純粋 Python の分析エンジンである [finops.py](../nexusmith/finops.py)（#74）と [risk_review.py](../nexusmith/risk_review.py)（#75）の入力仕様、計算・判定の前提、保留条件、および制約事項をまとめたものです。

## 共通インターフェースと前提

両モジュールは外部通信、ファイル入出力、現在時刻参照を行わない純粋関数として実装されており、JSON 安全（`allow_nan=False`）な入出力のみを扱います。

- `example()` : すべての必須項目と代表的なシナリオを含む架空の入力辞書を返します。
- `analyze(data)` : 入力を検証・評価し、以下の共通構造と機械可読な根拠辞書を返します。
  - `status`: `"ok"` または `"held"`
  - `summary`: 英語の簡潔な結論
  - `tables`: Excel シート名制限（31文字以内・禁止文字なし・一意）を満たす編集可能な表の配列（`name`、`headers`、`rows`）
  - `findings`: 検知した問題点や予算超過・順位変動などの一覧
- 入力の構造・型・範囲・日付（実在しない暦日を含む）・単位や参照の誤りは、`nexusmith.brief.require` により `INVALID_*` コードの `Problem` 例外として拒否します。
- 数値入力は十進文字列（例: `"150.00"`、`"0.15"`）または整数（真偽値は不可）を受け付け、浮動小数点（`float`）は精度劣化を防ぐため拒否します。

---

## #74 5年 TCO と FinOps 比較（`nexusmith/finops.py`）

### 入力構造と共通ベースライン

すべての配置案（AWS・Azure・GCP・OCI・オンプレミス・混在案）を同一の前提で比較するため、トップレベルに以下を指定します。

| 項目 | 内容と制約 |
|---|---|
| `fictional` | 架空データかどうかの真偽値 |
| `as_of` | 評価基準日（`YYYY-MM-DD` の実在暦日） |
| `hold_on_rank_reversal` | 任意（既定 `false`）。`true` の場合、感度試験で最安案が逆転した際に `held` とする |
| `baseline` | ワークロード名、地域、`horizon_years`（`5` 固定）、基準通貨（3文字 ISO コード）、税区分（`excluding` / `including`）、年成長率（`0`〜`5`）、性能前提（`peak_rps`、`p95_latency_ms`、`compute_vcpu`、`memory_gb`、`storage_tb`、`monthly_egress_tb`、`utilization_rate`）、可用性目標、復旧目標（`rto_minutes`、`rpo_minutes`） |
| `exchange_rates` | 基準通貨以外の通貨ごとの換算条件（`rate`、`as_of`、`source`）。未登録、`rate: null`、または `as_of`/`source` 欠落は保留対象 |
| `budget_controls` | 年間上限、5年上限、警告閾値比率、前年比スパイク検知比率、検知頻度、エスカレーション責任者 |
| `allocations` | 利用部門への配賦定義（部門名、コストセンター、配賦比率、配賦基準、責任者）。比率の合計は厳密に `1` が必須 |
| `optimization_owners` | FinOps 最適化施策ごとの対象指標、発動条件、責任者、見直し頻度、実施内容 |
| `sensitivity_scenarios` | 感度試験シナリオ（`egress_tb`、`utilization_rate`、任意の `fx_multiplier`） |
| `options` | 配置案一覧。環境は `aws`、`azure`、`gcp`、`oci`、`onprem`、`hybrid` から選択し、構成、地域、制約、`non_comparable_items`、`equipment_assets`、`cost_items` を記録 |

### 費用区分と単価メタデータ

各 `cost_items` は以下の7区分に分類します。

1. `compute`（計算）
2. `storage`（保存）
3. `network`（通信・データ転送）
4. `backup`（バックアップ・DR）
5. `license`（ライセンス）
6. `migration_parallel`（移行・並行稼働）
7. `facility_maintenance_ops`（設備・保守・運用費）

すべての費目には `pricing` メタデータ（`catalog_version`、`retrieved_date`、`currency`、`discount_terms`、`price_basis`）を必須とし、`price_basis` で架空単価（`fictional`）と実単価（`actual`）を明確に区別します。`fictional` の単価を含む比較では `price_basis_summary.procurement_quote_verified` が `false` となり、実見積と混同しません。

### 計算式と独立検算

すべての金額計算は `decimal.Decimal` による厳密な乗算・加算で実行します（除算による循環小数を発生させない式を採用しています）。

- 成長係数（`growth` を含むドライバー）: $(1 + \text{annual\_growth\_rate})^{y - 1}$
- 稼働率係数（`utilization` を含むドライバー）: $(1 - e) + e \times u$（$e$ は弾力性 `utilization_elasticity`、$u$ は稼働率 `utilization_rate`）
- 通信量ドライバー（`egress` / `egress_and_growth`）: $\text{egress\_tb} \times \text{egress\_share} \times \text{periods\_per\_year}$
- 割引・換算: $\text{ローカル金額} \times (1 - \text{discount\_rate}) \times \text{fx\_rate}$

独立検算（`_independent_reconcile`）では、主計算とは別に `fractions.Fraction` を用いてカテゴリ別・年度別に再集計し、主計算の5年 TCO および部門配賦の合計と厳密一致することを照合します。

### 保留条件（二重計上・為替不足・設備更新後ろ倒し・不確かな最安判定の防止）

以下のいずれかを検知した場合、`status` を `"held"` とし、`recommended_option` を `null` に保留します。

- `MISSING_FX_RATE` / `INCOMPLETE_FX_METADATA`: 必要通貨の為替レート欠落・未確認、または取得日・出典の不足（設備更新費用の通貨も含む）
- `DOUBLE_COUNTING_DETECTED`: 同一配置案・同一年での `coverage_key` 重複、または同一 `asset_id` に対する `capex` と `depreciation`/`lease` の重複計上
- `EQUIPMENT_REFRESH_DEFERRED` / `UNBOOKED_REFRESH_COST` は、耐用年数から求めた更新年より遅れる場合、計画がない場合、または費用に不足がある場合に該当します。5年以内に更新が必要な設備では、延期前の更新年から予定年まで（最長5年目）の同じ設備の資本支出を照合し、未計上分だけを調整後の TCO に加えます。購入時の費用と運用費は差し引きません。
- `MIXED_PRICE_BASIS`: 同一比較内で `fictional` 単価と `actual` 単価が混在している場合
- `UNVERIFIED_UNIT_PRICE`: 単価が `null`（未確認）の費目がある場合
- `MATERIAL_NON_COMPARABLE_ITEM`: `material: true` の比較不能項目が存在する場合
- `UNCERTAIN_LOWEST_COST`: 最安5年 TCO が同率タイ（0円タイを含む）または不完全な配置案がある場合
- `RECONCILIATION_MISMATCH`: 独立検算または部門配賦合計との不一致
- `SENSITIVITY_RANK_CHANGE`: `hold_on_rank_reversal: true` 指定時に感度試験で最安順位が逆転した場合

### 出力される編集可能な表

`Option Comparison`、`Annual Costs`、`Category Breakdown`、`Department Allocation`、`FinOps Controls`、`Sensitivity Checks`、`Reconciliation` の7表を出力します。

為替の出典不足や二重計上などで比較の根拠が崩れた場合、感度分析でも最安案を `HELD`、最安額と順位変動を `Unverified` と表示します。比較できる条件下で実際に順位が逆転した場合は、採用判断を保留しても逆転した事実を表示します。

---

## #75 セキュリティ・DevSecOps 評価と移行判定（`nexusmith/risk_review.py`）

### 入力構造とモデル要素

| 項目 | 内容と制約 |
|---|---|
| `fictional` / `as_of` / `system_name` | 架空フラグ、判定基準日（`YYYY-MM-DD`）、対象システム名 |
| `architecture` | 構成図 ID、現在の版（`diagram_version`）、審査済みの版（`reviewed_diagram_version`）、コンポーネント一覧（`current_rev` と `assessed_rev`、関連資産・境界）、保護対象（`assets`）、信頼境界（`trust_boundaries`）。版・根拠参照は `ID@版` 形式を必須とする |
| `evidence` | 版付き根拠台帳（`ref`、`title`、`kind`、`status`、`architecture_version`、`valid_until`、`source`）。`status` は `verified` / `missing` / `expired` / `stale` / `revoked` |
| `risks` | リスク台帳（保護対象・信頼境界、業務影響、固有/残余重大度、対策、`control_ids`、責任者、期限、残余リスク記述、版付き根拠、関連ゲート、状態、技術作業） |
| `devsecops_checks` | 開発から運用までの4段階（`development`、`build_ci`、`release_cd`、`operations`）と5領域（`access_control`、`dependency_verification`、`signing`、`monitoring`、`recovery_rollback`）の確認項目、`requirement_type`（`non_waivable` / `waivable`）、必須証跡、合否、責任者、期限、対象ゲート |
| `exceptions` | 期限付き例外（`check_id`、`risk_id`、`approver`、`expires_on`、`compensating_control`、`retest_condition`、`evidence_ref`、`status`） |
| `migration_gates` | 移行判定ゲート（工程、目標日、前提とする構成図の版、影響する資産・境界、必須確認項目、必須リスク） |
| `executive_statements` / `technical_tasks` | 任意の経営向け残余リスク説明と技術担当の作業一覧。追跡対象のリスクごとに経営説明を1件、作業を1件以上指定する。全行の責任者、期限、対象ゲートを台帳と照合し、説明の重複や不一致があれば該当ゲートの移行を保留する。両方を省略すると評価結果から一覧を導出する |

### 免除不可要件と期限付き例外の規則

- `requirement_type: "non_waivable"` の項目は、例外が承認済みであっても免除できません（`NON_WAIVABLE_EXCEPTION_ATTEMPTED` で拒否し、関連ゲートを保留）。
- `requirement_type: "waivable"` の項目に有効な例外を認めるには、以下をすべて満たす必要があります。
  1. `status == "approved"` であること（`pending` や `revoked` は不可）
  2. `approver`、`expires_on`、`compensating_control`（代替策）、`retest_condition`（再試験条件）、`evidence_ref`（承認証跡）がすべて記入されていること
  3. 承認者（`approver`）が確認項目およびリスクの責任者（`owner`）と別人であること（自己承認は `SELF_APPROVED_EXCEPTION`）
  4. `as_of <= expires_on` であること（超過時は `EXPIRED_EXCEPTION`）
  5. 承認証跡 `evidence_ref` が有効（`verified`・期限内・現行構成図版と一致）であること
- 有効な期限付き例外により一時猶予されたゲートは `conditional_go` となり、経営向け残余リスク説明と技術作業一覧の両方に引き継がれます。

### 移行判定の保留条件と経営・技術の整合性確認

以下のいずれかに該当する場合、関連する移行判定ゲートを `"held"` とし、全体の `status` を `"held"` とします。

- **構成変更（`ARCHITECTURE_CHANGED`）**: 構成図の版が審査済み版と異なる、ゲートの前提版と異なる、コンポーネントの `current_rev != assessed_rev` が発生している、または根拠の `architecture_version` が現行版と異なる場合（コンポーネント単位の変更は影響する資産・境界を持つゲートのみを的確に保留）
- **証跡不備（`MISSING_EVIDENCE` / `EXPIRED_EVIDENCE` / `STALE_EVIDENCE` / `REVOKED_EVIDENCE`）**: 必須証跡が未登録、欠落、期限切れ、陳腐化、または失効している場合
- **例外不備・期限切れ（`NON_WAIVABLE_EXCEPTION_ATTEMPTED` / `EXPIRED_EXCEPTION` / `INCOMPLETE_EXCEPTION` / `UNAPPROVED_EXCEPTION` / `SELF_APPROVED_EXCEPTION` / `INVALID_RISK_EXCEPTION`）**: 免除不可要件への例外、期限切れ・取消・項目不足の例外、または有効な例外がないまま例外受容を主張するリスク
- **段階・領域の網羅不足（`MISSING_STAGE_COVERAGE` / `MISSING_DOMAIN_COVERAGE`）**: 4段階・5領域のいずれかに確認項目が未割当の場合
- **リスク未対策・期限超過（`OVERDUE_REMEDIATION` / `UNMITIGATED_HIGH_RISK` / `FAILED_CHECK`）**
- **経営説明と技術作業の不一致（`EXEC_TECH_ALIGNMENT_MISMATCH`）**: 追跡対象リスクの欠落、責任者・期限・残余重大度・対象ゲート・想定ゲート判定の食い違いがある場合

### 出力される編集可能な表

`Assets & Boundaries`、`Risk Register`、`DevSecOps Checks`、`Exceptions`、`Migration Gates`、`Exec vs Tech Sync` の6表を出力します。

---

## 制限事項

- `example()` に含まれる単価、為替レート、構成図、証跡 ID、承認記録はすべて架空の検証データです。実案件では一次資料・実見積・実測証跡へ置き換え、担当者と承認者が内容を確認してください。
- 本エンジンは数値計算、規則照合、整合性検査を自動実行しますが、見積や証跡の真偽、法務・契約条項の解釈、および最終的な投資・移行承認は人が判断します。
- CLI 統合、Markdown 出力、Excel ワークブック描画は呼び出し側（統合レイヤー）が担います。
