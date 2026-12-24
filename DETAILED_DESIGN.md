# nexusmith 詳細設計書

| 項目 | 内容 |
|---|---|
| 文書 ID・版 | DD-001 / 0.1（初版案） |
| 作成日 | 2026-12-24 |
| 設計の根拠 | [基本設計書 BD-001 第0.2版](./BASIC_DESIGN.md) ・ [コンセプト文書](./CONCEPT.md) |
| 対象 | Phase 0a〜0d の中核処理、1a〜1c の顧客提案、2 の外部連携。Phase 3・4 は拡張時の契約まで |
| 利用者 | 共通処理・ホスト連携・スキル・媒体別処理の実装担当、試験担当、案件管理者 |
| 状態 | 実装前。操作名・データ例は設計仕様。保存方式と実行技術は Phase 0a、各ホストの能力は Phase 1a で検証する |

**最初に通す処理**は、年間保守費の訂正を受け、変更案を人が承認し、必要な箇所だけを更新候補にするところまでです。1.2億円を1億円に訂正すると、5年間の総額は6億円から5億円になり、上限5.5億円の判定が変わります。予算上限の出典は再確認し、予算超過を前提とした提言を反証工程に戻します。人が編集した想定問答は上書きしません。

| 実装したいこと | 参照先 |
|---|---|
| 共通処理を呼び出す | [1. 構成と責務](#modules) ・ [2. 操作契約](#api) ・ [3. 案件と権限](#guard) |
| 案件を安全に保存する | [4. データ構造](#records) ・ [5. 保存と復旧](#store) |
| 訂正を計算と判断につなぐ | [6. 情報源と再確認](#source) ・ [7. 計算と判定](#evaluate) ・ [8. 変更案と承認](#change) |
| 専門家と制作を動かす | [9. 実行管理](#runtime) ・ [10. 専門家とアドミ](#roles) ・ [11. 成果物と納品候補](#media) |
| ホスト・外部サービスと接続する | [12. アダプターと外部操作](#adapters) ・ [13. 記録・移行・配布](#ops) |
| 実装を検証する | [14. 試験データと受入試験](#tests) ・ [15. 実装順序と未確定事項](#plan) |

<a id="modules"></a>

## 1. 構成と責務

### 1.1 実行単位

1回の呼び出しは、認証済みの利用者が一つの案件に対して行う一つの論理操作です。処理の途中で確認や外部応答が必要になったら、再開に必要な情報を保存して呼び出しを終了します。次回は案件に保存された進捗から開始します。ホストの会話履歴が消えても、採用した入力と承認対象を特定できるようにします。

```mermaid
flowchart LR
    H["Claude Code / Codex"] --> E["入口・要求検査"]
    E --> G["本人・案件・権限の照合"]
    G --> D["操作の振り分け"]
    D --> A["根拠・試算・変更案"]
    D --> W["工程・専門家・制作"]
    W --> A
    A --> P["書き込み直前の再検査"]
    W --> P
    P --> S["案件ストア"]
    P --> X["許可された外部操作"]
    X --> S
    S --> R["読者別の結果"]
    R --> H
```

### 1.2 モジュール境界

下表の名前は実装時の分割案です。処理間では検査済みの値と版付き参照を渡します。保存先のパスや接続資格は共通処理の内部に閉じます。

| モジュール | 主な関数と戻り値 | 変更できる範囲 |
|---|---|---|
| `entry` | `decode(bytes) → Request`、`encode(Result) → bytes` | 形式検査と表示。依頼本文で本人情報を上書きできない |
| `identity` | `resolve(session, selector) → ProjectContext` | 利用者が閲覧可能な案件の対応表だけを参照 |
| `policy` | `authorize(context, action, inputs, destination) → Permit` | 許可、確認待ち、禁止、理由、期限を返す。書き込みを実行しない |
| `commands` | `dispatch(context, request) → Result` | 操作の開始、依存処理の呼び出し、確定と後続処理を調整 |
| `store` | `snapshot(uid) → Snapshot`、`commit(expected, delta) → Receipt`、`recover(uid)` | 採番、管理記録の永続化、版切替、復旧を一元管理 |
| `sources` | `inspect(handle) → SourceCandidate`、`verify(fact, source) → Verification` | 原本を読み、引用位置と照合結果を返す |
| `ledger` | `validate(records) → Graph`、`evaluate(graph, scope) → Evaluation` | 純粋な型・参照・計算・判定。ファイルやネットワークにアクセスしない |
| `changes` | `preview(snapshot, patch) → ChangeSet`、`checkApply(change, current) → Delta` | 更新先と無効化対象を計画し、確定前に同一性を検査 |
| `workflow` | `plan(goal, catalog) → TaskGraph`、`advance(event) → Transitions` | 待機、起動枠、委任、再試行、工程の状態遷移を決定 |
| `artifacts` | `read(handle) → Elements`、`merge(B,C,N) → EditPlan` | 現物を読み、編集候補を隔離領域に作る |
| `quality` | `inspectPackage(candidate) → Review` | 指摘と判定を返す。検証対象の現物は変更しない |
| `adapters` | `probe() → Capabilities`、`execute(permit, op) → Receipt`、`reconcile(op) → Outcome` | 実環境の許可範囲で入出力を実行 |

`Snapshot` は案件 UID、確定 ID、各版、採用レコードへの読取専用参照を束ねます。`Delta` は追加する不変レコード、現行版の差替え、無効化、後続タスク、予約した承認の使用を含みます。`Permit` は今回の呼び出しに限る内部値です。別セッションへの引き継ぎ時は再発行します。

### 1.3 設計上の制約

- 依存方向はホスト、共通操作、業務規則の順です。業務規則からホストの API やプロンプトを呼び出しません。
- AI の回答、外部資料、手編集ファイルは入力候補です。業務データを更新するには、型検査、差分確認、必要な承認、確定処理を経ます。
- 同じ案件の確定処理は直列化します。分析、原本の取得、人の回答待ち、外部通信の間は案件全体の書込ロックを保持しません。
- 失敗時には、保存された範囲、未完了の範囲、安全に再試行できる操作を別々に返します。

<a id="api"></a>

## 2. 操作契約

### 2.1 呼び出し形式

共通 CLI の仮称を `nexusmith invoke` とします。標準入力で UTF-8 の JSON オブジェクトを1件受け、標準出力で応答を1件返します。標準エラーに本文、秘密情報、接続先の生のエラーを出しません。ホスト内から関数として呼び出す場合も同じ入力検査と結果形式を使います。

| 項目 | 型・制約 | 検査時点 |
|---|---|---|
| `schema_version` | 文字列。初版は `"1.0"` | デコード時に対応表を確認 |
| `operation_id`、`action` | 採番済みの操作 ID と下表の操作名 | 入口が未発行時に確保。再試行は元の ID を指定 |
| `customer_id`、`project_id`、`project_uid` | 既存案件では3項目を照合。作成時は UID を発行。初回の `open` は前二者から解決可能 | 本文、候補一覧、原本の取得前 |
| `workflow_id`、`purpose` | 作業に紐付く操作ではワークフロー ID が必須。目的は常に必須 | 案件解決後に許可目的を確認 |
| `expected_content_rev`、`policy_ref` | 業務データ変更時は正整数の基準版と対象のポリシー参照 | 作成・適用の両時点で検査 |
| 操作別の項目 | 操作名ごとの型で検査。未知キー、重複キー、不正な列挙値は拒否 | 外部接続と保存の前 |

利用者の認証情報と人の承認証跡は信頼できる経路から別に受け取ります。操作 ID の予約は案件解決後に行います。案件作成時に限り、認証済みの顧客領域で作成依頼の ID と発行した UID を対応付け、応答喪失後の二重作成を防ぎます。

### 2.2 共通操作17件の必須入力と結果

下表の入力は共通項目に追加するものです。省略可能な項目には `?` を付けます。工程・作業・成果物の更新には読み出した対象版を渡します。

| 操作 | 追加の入力 | 正常時の返却・保存 |
|---|---|---|
| `project.create` | `question, owner, mode, initial_policy` | UID、初期目録、管理領域。作成権限と顧客内の番号重複を検査 |
| `project.open` | `requested_mode?` | 対応版、権限、未照合操作の有無。指定モードで権限を拡大しない |
| `workflow.start` | `audience, required_outputs, deadline, budget` | 新しい `WFL` と開始条件。前回の成果は参照だけを引き継ぐ |
| `source.register` | `provider, account_ref, resource_id, source_policy_ref` | 原本版、引用可能範囲、取得漏れ、候補 ID |
| `source.refresh` | `source_ref, locators?` | 現行版との差分、照合候補、確認できなかった範囲 |
| `plan.build` | `goal, stage_names, capability_requirements` | 工程、タスク、依存順、必要な人の確認 |
| `task.run` | `task_ref, input_refs, budget_request` | 実行 ID、結果候補、使用量、次の状態 |
| `change.preview` | `target_ref, candidate` または `changes[]` | `CHG`、適用用の操作 ID、識別値、判定差分、更新先、競合 |
| `change.apply` | `change_id, intent_digest, approval_refs[]` | 確定 ID、新しい版、再評価・未更新の対象 |
| `decision.record` | `question, choice_ref, basis_refs, reason, revisit_if` | 本人確認済みの `DEC` を追記し、業務データ版を進める |
| `approval.record` | `challenge_id, response` | 確認経路の証跡と照合して `APR` を保存。操作は未実行 |
| `artifact.preview` | `artifact_ref, bindings, expected_version, baseline_ref?` | 要素別の編集計画、競合、候補版、適用用操作 ID |
| `artifact.apply` | `edit_plan_ref, expected_version, intent_digest, approval_refs[]` | 読み戻した版、更新した要素、保留箇所、比較基準 |
| `review.run` | `target_refs, checks, min_independence` | `REV`、`FND`、検査不能箇所、差し戻し先 |
| `package.prepare` | `audience, required_files, artifact_refs, review_refs, approval_refs[]` | 読者別の `PKG`、`ready` または `held`、未充足理由 |
| `project.status` | `workflow_id?` | 現行版、待機理由、残予算、未照合操作。許可された範囲に限定 |
| `project.resume` | `workflow_id, task_ref?` | 復旧結果、再利用できる結果、再実行対象、待機条件 |

新規登録は `changes[]` 内の `add` と作業内の一時 ID で表します。既存の訂正は `replace` と版付き参照、廃止は `retire` と理由を指定します。一時 ID は同じ変更案の中だけで解決し、確定前に正式 ID との対応を固定します。既存の ID と過去の版は再利用しません。

| `changes[].op` | 必須の項目 | 制約 |
|---|---|---|
| `add` | `temp_id, type, fields` | `temp_id` は同じ変更案の中で一意。正式 ID、作成者、確定版は共通処理が設定 |
| `replace` | `target_ref, fields, reason` | 許可された業務項目だけを置換。ID、版、案件 UID、作成者は指定不可 |
| `retire` | `target_ref, reason` | 現行参照からの除外。過去の参照は保持し、依存先が残れば同じ案で差替えまたは保留を指定 |

単一項目の `target_ref, candidate` は原本照合後に同じ変更形式へ展開します。一つの変更案に同一レコードへの複数の更新が含まれる場合は、順序に依存しない一つの差分にまとめられなければ拒否します。

### 2.3 応答とエラー

応答は `operation_id, status, committed, result, issues[]` を持ちます。案件を特定できる場合は該当する版も返します。`committed` は要求の対象となる業務データ・現物変更が確定したかを示します。進捗だけの保存は `result` に保存した参照を返します。外部処理の成否が不明な場合は `null` として再送を止めます。

| 終了値 | `status` | 呼び出し元の挙動 |
|---:|---|---|
| 0 | `ok` | 結果を表示。プレビュー成功と納品可否はそれぞれの結果で判定 |
| 10 | `partial` | 未処理の対象を明示し、成功済みの処理を繰り返さない |
| 11 / 12 | `needs_input` / `needs_approval` | 回答者、質問、対象版、再開条件を保存 |
| 20 / 21 | `denied` / `conflict` | 権限違反は停止。競合時は現物や基準版を再取得 |
| 22 / 23 | `unsupported` / `failed` | 未対応の能力またはエラーを表示し、代替手段・復旧条件を返す |
| 24 | `unknown` | 成否の照合に限定。照合できるまで自動再実行しない |

`issues[]` の各要素には `code, path?, affected_refs[], retry, next_action` を持たせます。`retry` は `never / after_input / after_refresh / after_reconcile` のいずれかです。形式不正は `INVALID_REQUEST`、参照不正は `INVALID_REFERENCE`、単位・税区分の不整合は `UNIT_MISMATCH / TAX_MISMATCH` とし、残る理由は[基本設計書のエラー一覧](./BASIC_DESIGN.md#operations)を使います。

```json
{
  "operation_id": "OP-0044",
  "status": "conflict",
  "committed": false,
  "content_rev": 18,
  "result": null,
  "issues": [{
    "code": "STALE_REVISION",
    "path": "expected_content_rev",
    "affected_refs": ["F-012@1"],
    "retry": "after_refresh",
    "next_action": "change.preview"
  }]
}
```

これは別の訂正が先に版18を確定した場合の例です。既に同じ操作が完了していれば、権限を確認したうえで当該操作の確定結果を返します。

<a id="guard"></a>

## 3. 案件の識別と権限判定

### 3.1 入口で確認する情報

| 情報 | 信頼する取得先 | 不一致時の扱い |
|---|---|---|
| `principal` | 認証済みのホストまたは管理下の利用者セッション | 未認証時は案件を開かない |
| `executor` | 処理を実行するアカウント、接続資格、割当済み役割 | 依頼者と実行者の両方に許された範囲に限定 |
| `approver` | 人だけが応答できる確認経路と現行の承認者名簿 | 名前の記述やモデル生成の応答では承認を発行しない |
| `customer_id, project_id, project_uid` | 認証済み管理領域内の対応表 | 未登録、別顧客、UID 不一致は同じ `POLICY_DENIED` を返す |
| `root_handle` | 対応表に登録された作業領域 | 任意の絶対パスや別案件へ解決されるリンクを拒否 |

対応表の主キーは `project_uid`、一意制約は `(customer_id, project_id)` です。作成時は番号を予約して `initializing` にし、初期ポリシーと目録を検証後に `active` にします。初期化中断時は同じ作成依頼で照合します。登録外の領域を走査して候補を探しません。案件終了後は `closed` とし、新規作業を禁止します。

案件を開くときは先に管理領域で本人と所属を照合し、許可されたルートの識別情報と案件 UID を再確認します。以降、ファイルは登録ルートからの相対参照で扱い、実際の読取・作成先が許可領域内にあるか確認します。検索、キャッシュ、一時ファイル、ログ、バックアップのキーにも UID を含めます。

### 3.2 許可の計算順

1. 操作の実行主体、対象、利用目的、読者、保管場所、送信先、処理環境を具体化します。「資料を整理する」を一覧取得、本文読取、ローカル作成、外部 AI 処理など個別の操作に分解します。
2. 案件の現行 `POL`、入力ごとの原本側の実権限、入力元の制約、役割、タスク、接続先の能力を読みます。依存元が未解決の場合は推測で許可しません。
3. 許可集合は積集合、禁止条件は和集合、保持期限は最も早い期限を使います。機密区分は案件で定めた順序の最も厳しいものを継承します。比較不能なら対象の処理を保留します。読取、複製、外部 AI への入力、社外共有を独立して検査します。
4. 禁止があれば `denied`、条件を確認できなければ `needs_input`、許可済みでも必要な承認がなければ `needs_approval` とします。権限のある人が社外送付・公開を実行する場合は、プラグインは送付候補の作成までで終了します。
5. 読取、委任、書き込み、納品候補の引き渡しの直前に再検査します。取消を検知したら、対象の利用許可とキャッシュを無効化し、進行中の処理に停止を通知します。遅れて返る結果は隔離し、既に実行された処理は照合対象にします。

例えば、社内限定かつ外部 AI 処理不可の原価から算出した利益率には同じ制約が残ります。原価を表示から隠しても、社外版の表やクラウド上のモデルに渡せません。利用範囲を変更する場合は原本の許諾、管理者の権限、個別承認を確認して `POL` の新版を発行し、派生物を再検査します。

### 3.3 工程確認と操作承認

[基本設計書のモード別規則](./BASIC_DESIGN.md#policy)をデータ化し、`mode × stage × action × destination_kind` で検索します。結果は `automatic / confirm / confirm_exact / human_only` の順に厳しくなります。該当規則がない操作は実行を許可しません。

| 条件 | 必要な確認 |
|---|---|
| Auto / Guided / Strict | 完成後 / 問い・提言・最終納品 / 各工程の節目。Strict の初回は計画と開始許可を先に取得 |
| 案件内の検索、作業用の新規作成、未送信の下書き | 許可済み範囲で実行。Strict は該当工程の開始許可が必要 |
| 社内クラウド新規保存、ローカル Git コミット | Auto は許可済み範囲、Guided・Strict は事前確認 |
| 既存ファイルの更新 | Auto は許可済み範囲で差分記録、Guided・Strict は対象差分の承認 |
| 社内 Git push、PR・MR 作成 | 全モードで事前確認 |
| 社内送信、削除、権限変更 | 全モードで宛先・対象・内容を固定して個別承認 |
| 社外送付、外部共有、公開投稿 | 全モードで人が実行 |

厳しい案件条件を追加できます。例示する保守費案件では訂正の採用にも個別承認を設定します。進捗の保存や承認応答の記録は開始時に許可した管理領域内で行い、承認を保存するための再帰的な承認要求を作りません。

<a id="records"></a>

## 4. データ構造と参照制約

### 4.1 共通型

[基本設計書の主要レコード](./BASIC_DESIGN.md#model)をフィールド一覧の正本とし、本章は符号化、必須条件、結合キー、更新時の検査を定義します。

| 型 | 格納・検査規則 |
|---|---|
| `ProjectUid` | 作成時に発行する UUID 文字列。外部の案件番号を変更しても不変 |
| `RecordId` | 登録済みの型接頭辞、ハイフン、3桁以上の十進通番。接頭辞ごとの最大採番値を保持。欠番は許容 |
| `Ref<T>` | `ID@rev`。版は1以上の整数。読込時に UID、接頭辞、型、版の存在を照合 |
| `Instant` | タイムゾーン付き時刻を UTC に変換して保存。業務日付は `YYYY-MM-DD` と対象地域を保持 |
| `DecimalText` | 符号、整数部、任意の小数部からなる10進文字列。指数表記、桁区切り、NaN、無限大を拒否。原文の精度を保存 |
| `Quantity` | `value, unit, period?, tax?, scenario_ref?`。税は `inclusive / exclusive / not_applicable / unknown`。比較に必要な情報の欠落は未判定 |
| `Locator` | 原本の種別と再特定用のキー。表示用位置、抽出方法、原文照合に使う内容識別値を併記 |
| `Digest` | 入力の正規化方式とアルゴリズムを付けた内容識別値。初版案は `v1:sha256:` と小文字16進64桁。本人確認には用いない |
| `Result<T>` | `value` または `reason, missing_refs[], owner, next_action`。未確認を空文字・0・偽へ変換しない |

永続レコードの共通項目は `project_uid, id, rev, type, created_at, created_by` です。型ごとの必須フィールドを加え、追加項目は `extensions.<namespace>` に限定します。YAML は単一文書の文字列キー、配列、基本値だけを許可し、重複キー、任意のタグ、別名参照、暗黙の型変換による識別子の変化を拒否します。

### 4.2 保存先と関連

| 区分 | ID・記録 | 参照と一意性 |
|---|---|---|
| 業務データ | `SRC, F, AS, SCN, CALC, E` | 原本版は `provider + account_ref + resource_id + source_version` で識別。事実の出典と位置は必須。計算入力は順序も保持 |
| 業務データ | `HYP, OPN, CLM, ALT, CST, RSK, OQ` | 仮説は検証方法、主張は根拠参照、選択肢と制約は出所、リスクと未解決事項は担当者を必須とする |
| 業務データ | `CR, REC, DEC, KNW` | 基準は種別別の規則、提言は比較案・判断条件、決定は判断者と当時の根拠を固定。知識は案件内で利用した版への参照 |
| 利用条件 | `POL` | 案件の現行版と原本の制約を別に保持。対象外の主体や操作を暗黙に許可しない |
| 進捗・証跡 | `CHG, VER, APR, OP` | 適用用 OP は変更案ごとに一意。同一操作の完了は1回。VER は根拠版・照合原本版・位置・実行ごとに追記 |
| 実行管理 | `WFL, STG, TASK, RUN` | 親の存在と同一案件を検査。`(task_id, attempt)` は一意。作業間の依存は同じ WFL 内に限定 |
| 媒体管理 | `ART, BASE` | `(artifact_id, rev, element_id)` は一意。比較基準は検証済みの現物版と管理対象の内容に結び付ける |
| 検査・納品 | `REV, FND, PKG` | 検査対象版、作成者・検証者、指摘位置、読者別の構成を記録。承認履歴は構成内容と分けて保持 |

版付き参照を3種類に区別します。`depends_on` は計算・判断の有向非巡回グラフの辺、`uses` は作業・成果物・承認が参照した版の履歴、`verified_against` は照合原本の履歴です。履歴の逆引きは計算グラフの辺に含めません。`DEC` は変更の影響を受けても当時の版を固定し、再確認タスクを発行します。

### 4.3 具体例

次は採用済みの事実の例です。数値が同じでも期間や税区分を変えた場合は、別の根拠版として扱います。税区分は試験用の仮定です。

```yaml
project_uid: "d8f247d3-98ac-4cc3-a414-6b2fa43cf1bc"
id: F-012
rev: 1
type: fact
created_at: "2026-12-24T00:00:00Z"
created_by: "user-01"
subject: current_system
metric: annual_maintenance_cost
value: "120000000"
unit: JPY/year
tax: exclusive
source_ref: "SRC-0042@1"
locator: "運用費!C12"
confidence: high
```

表計算の位置は読込時にシート ID、項目名、行の業務キー、列の意味と対応付けます。`運用費!C12` だけで訂正先を決めません。参照先の削除や行移動で一致候補が複数になった場合、`EVIDENCE_GAP` と位置の候補を返します。

### 4.4 版の進め方

| 事象 | 進める版 | 固定するもの |
|---|---|---|
| 訂正の候補作成、承認、照合履歴の追加 | `workflow_rev` | `content_rev` と採用済み根拠 |
| 原本新版の採用 | `content_rev`、`SRC.rev`、確定を伴う進捗版 | 一致を確認した根拠の `rev` |
| 根拠訂正の採用、人の決定の記録 | `content_rev`、変更対象の `rev`、対応する進捗版 | 変更と無関係なレコード、過去の決定 |
| 許可範囲の変更 | `POL.rev` と進捗版 | 当時の出典・判断。現行の利用可否は直ちに再計算 |
| 成果物の検証済み更新 | `ART.rev`、新しい比較基準、進捗版 | 台帳の数値、外部接続先が発行した版の原表記 |
| 移行 | `schema_version` と移行記録 | 意味が不変なら業務データの ID・版を維持 |

一つの業務確定で複数の事実・計算・基準が変わっても `content_rev` の増分は1です。`policy_rev` と `artifact_rev` はそれぞれ該当する `POL.rev` と `ART.rev` を表します。

<a id="store"></a>

## 5. 物理配置・確定処理・復旧

### 5.1 保管レイアウト

[コンセプト付録B](./CONCEPT.md#operations)の領域を使います。以下は追加する管理ファイルの例です。山括弧内は案件ストアが解決します。

```text
projects/<customer-id>/<project-id>/
  project.yaml
  access-policy.yaml
  00-administration/
    state/
      current                        現行目録への参照と確定 ID
      manifests/<commit-id>.yaml     確定候補ごとの不変目録
      staging/<commit-id>/           未確定の作業領域
      workflow/                      ファイル方式の進捗正本
      workflow.sqlite                SQLite 併用時の進捗正本
    decisions/<id>/<rev>.yaml
  01-sources/<id>/<rev>.yaml
  02-evidence/<id>/<rev>.yaml
  03-research/  04-analysis/  05-recommendations/
  06-production/<artifact-id>/
    bindings/<rev>.yaml
    baselines/<baseline-id>/<rev>.yaml
    candidates/<operation-id>/
  07-review/<review-id>/
  08-deliverables/<audience>/<package-id>/<rev>/manifest.yaml
  09-archive/
  logs/
```

案件ごとの進捗正本は `workflow/` と `workflow.sqlite` から一方を選びます。人が読む一覧、Git に記録する許可済みの履歴、検索索引は再生成できる出力です。原本の複製が禁止された場合、`01-sources/` には許可された識別情報だけを置きます。複製禁止には作業用キャッシュやバックアップも含めます。

目録は `schema_version, customer_id, project_id, project_uid, content_rev, commit_id, previous_commit_id, entries[]` を持ちます。各要素は `ref, relative_path, digest` の組です。目録にないファイルを走査して現行値を推定しません。本文とメタデータを分ける場合は両者の識別値を同じ目録に含めます。

### 5.2 進捗ストアの論理表

下表は案件ごとに独立させます。SQLite 併用案では表と制約、ファイル案では同一のキーを持つ版付き記録と目録の整合性検査で実現します。更新前の値が必要な記録には追記型の履歴を残します。

| 表 | 主キー・一意制約 | 必須列または検査 |
|---|---|---|
| `state_head` | `project_uid` | `workflow_rev, applied_commit_id, policy_ref, schema_version`。案件ごとに1行 |
| `sequence` | `prefix` | `last_issued`。発行済み値を減らさない |
| `record_history` | `(id, rev)` | `type, payload, actor_ref, created_at, workflow_rev`。内容を上書きしない |
| `record_head` | `id` | `rev` が履歴の同じ ID に存在。比較対象の版を条件に更新 |
| `operation` | `operation_id` | `action, intent_digest, principal, status, expected_version?, receipt_ref?`。同じ ID に異なる意図は不可 |
| `approval_use` | `approval_ref`、操作承認の `operation_id` も一意 | `status, commit_id?, used_at?`。予約解除、使用、取消を履歴に残す |
| `recovery` | `commit_id`、同時に未処理の確定は案件ごとに最大1件 | `operation_id, old_head, new_head, delta_ref, approval_ref?, phase` |
| `run_attempt` | `run_id`、`(task_id, attempt)` も一意 | `role_id, input_digest, state, lease_until, generation, result_ref?` |
| `budget_reservation` | `(run_id, dimension)` | `scope_id, reserved, actual?, unit, status`。負数と単位混在は拒否 |
| `verification_index` | `(evidence_ref, checked_source_ref, locator_key, verification_ref)` | `result, checked_at`。検索用。照合結果の正本は `VER` |
| `reverse_edge` | `(snapshot_key, edge_type, from_ref, to_ref, element_key)` | 入力から依存先を検索。要素なしは空のキー。再生成可能 |

履歴のペイロードと同じ項目を検索用に持つ場合は、履歴から作った索引として扱います。外部操作記録、承認の使用、復旧記録は再生成可能な索引から推測しません。進捗の更新は一つのトランザクション、または進捗目録の一回の切替で確定します。

### 5.3 同時更新と確定点

```mermaid
sequenceDiagram
    participant C as 共通操作
    participant S as 案件ストア
    participant W as 進捗正本
    participant F as 業務データ
    C->>S: 基準版、変更案、操作、承認
    S->>S: 排他取得、復旧確認、現在の権限と版を再照合
    S->>F: 新しいレコードと目録を永続化
    S->>W: 復旧情報と承認の予約を確定
    S->>F: current を旧版から新版へ切替
    S->>W: 後続処理、承認使用、完了結果を一括確定
    S->>S: 目録と進捗の確定 ID を照合し排他解除
    S-->>C: 確定結果
```

1. `project_uid` ごとの排他を取得します。書込プロセスが落ちた場合に解放できる仕組みを使用します。排他を保証できない共有領域は更新先にしません。
2. 未照合の確定を復旧し、同じ操作 ID の完了結果を検査します。権限と意図が一致した再試行なら既存の結果を返します。新規処理では `expected_content_rev`、対象版、承認、現行の利用条件と原本の確認結果を比較します。
3. 変更したレコード、新目録、進捗更新内容を一時領域に書き出し、全参照、内容識別値、空き容量を検査します。不変ファイルの保存を完了してから、旧・新目録の参照、操作 ID、承認予約、再適用可能な進捗差分を `prepared` として永続化します。
4. 旧目録が予定どおりであることを確認し、同じファイルシステム内で `current` を原子的に置き換えます。ファイルと格納ディレクトリの永続化を確認します。**この切替が業務データの確定点です。**
5. `commit_id` を使って進捗差分を一度だけ反映します。承認の使用、変更案の適用済み状態、古い結果の無効化、タスクの追加、応答をまとめて確定します。公開する `workflow_rev` はこの論理更新で1だけ進めます。内部の準備記録だけでは進めません。
6. 読取側は `current.commit_id = state_head.applied_commit_id` と未処理の復旧記録がないことを確認してスナップショットを取得します。読取中に版が変わった場合は取得し直します。保存先ごとのトランザクションが別でも、中間状態は返しません。

### 5.4 中断した位置と復旧処理

| 観測した状態 | 処理 | 再開後の保証 |
|---|---|---|
| 作業ファイルだけが存在 | 参照されていない候補を隔離。旧版から再開 | 未採用の内容は利用しない |
| `prepared` かつ旧目録 | 切替なしを確かめ、準備を中止。予約を解放し同じ操作の再検査を可能にする | 承認は無条件に使用済みにならない |
| `prepared` かつ新目録 | 新目録を検証し、保存済みの進捗差分だけを再現 | 台帳を再更新せず、承認と後続タスクは各1回 |
| 進捗反映済みで応答だけ喪失 | 保存した確定結果を開示可能な範囲で返す | 新しい版を発行しない |
| 目録破損、別の確定 ID、必要な差分の欠落 | `STORE_UNAVAILABLE`。通常操作を止め、検証済みのデータ・進捗を一組で復旧 | 成否不明の操作を未実行とみなさない |

進捗だけの更新は `workflow_rev` の一致を条件にします。別タスクの進捗が先に変わった場合は、対象の状態、予算、依存条件を読み直して遷移の可否を再評価します。外部ファイルやクラウドへの書き込みはこの確定処理の外で行い、[第12章](#adapters)の方法で結果を照合します。

<a id="source"></a>

## 6. 情報源の登録・訂正・再確認

### 6.1 原本と引用箇所の識別

| 原本 | 安定した識別情報 | 位置の補助情報・確認すること |
|---|---|---|
| ローカルファイル・クラウド文書 | 管理下のファイル ID または接続先と文書 ID、版 | 許可領域、内容識別値、置換・移動の有無 |
| 表計算 | 文書・シート・表の ID、業務行キー、列名 | セル位置、式と参照入力、単位、税区分。表示値だけの一致で確定しない |
| PDF・文書・OCR | 文書版、ページまたは節、引用範囲 | 原文との一致、表の見出し、脚注、読取精度。低信頼箇所は人が確認 |
| メール・チャット | アカウント、スレッド、メッセージ ID、編集版 | 発言者、発言時点、添付 ID、前後の文脈。引用転送を独立した裏付けに数えない |
| GitHub・GitLab | 接続先、リポジトリ ID、コミットまたは項目 ID・版 | パス、行範囲、Issue・PR・MR の対象、更新時刻 |

接続先が安定した版を返せないときは、許可された範囲の内容識別値と取得時点を記録します。部分取得しかできない場合は、対象外の範囲と確認不能の理由を返します。存在しないと断定できる範囲を超えて「該当なし」と表示しません。

### 6.2 再確認の処理

手動指示、開始・再開、制作前、納品候補の確定直前に実行します。担当は AD02・AD03・AD04・AD06、出典の整理は R03、事実確認は Q02 です。Phase 0 では同じ手順を架空データと固定した照合結果で実行します。

1. 対象の `resource_id` から現在使用している根拠を逆引きします。過去に一致確認を行った根拠も、採用時の `source_ref` の版をまたいで取得します。
2. 原本の最新版と実権限を確認します。新しい原本版は候補として登録し、引用位置、原文、値、単位、期間、税区分、意味、確信度、許可条件を比較します。
3. 下表に従って根拠ごとの照合結果と再計算の起点を作ります。位置が移動しただけなら、業務キーと文脈の一致を確認して新しい位置を `VER` に記録します。
4. 新版採用時に `SRC` と必要な根拠の新版を一括確定し、対応する `VER` を進捗へ反映します。権限取消や未確認の検出は、訂正の採用待ちでも利用制限に即時反映します。

| 比較結果 | `VER.result` | 根拠と下流の扱い |
|---|---|---|
| 値、意味、適用条件が一致 | `unchanged` | 根拠版を維持。表示位置だけが変われば該当する出典表記を確認 |
| 値、単位、期間、税、意味、確信度が変化 | `changed` | 根拠の訂正候補を作成し、依存先を再評価 |
| 同一条件で異なる根拠が併存 | `conflict` | 両方の出典を残し、採用理由が確定するまで該当する判断を保留 |
| 位置不明、取得不能、文脈が不足 | `unverified` | 元の履歴を保持。現在の判定は `unknown` とし、確認先を提示 |
| 利用条件が変化 | `restricted` | 許可を再計算し、禁止された目的・媒体の利用を止める。数値の一致で解除しない |

複数の差分がある場合は `checks` にすべて記録します。使用の可否を先に判定し、禁止された内容は追加取得しません。照合の有効性は根拠版、現行原本版、位置、許可範囲の組で確認します。確認日時だけで別版に流用しません。 原本の読取権限を失った場合、利用判定は `restricted` となり、原本を読めなかった引用箇所の照合状態は `checks.evidence = unverified` となります。

### 6.3 知識の更新

`KNW` は公開・社内・案件限定の配布範囲に分け、`source_ref, version, product?, edition?, valid_from, expires_at, checked_at, owner, permitted_use, status, successor_ref?` を保持します。新規採用前に出典、利用条件、適用対象、回帰試験を確認します。期限切れ、廃止、対象版の不一致は新規選定から除外します。既存案件の影響は案件内で `RUN.knowledge_refs` から逆引きします。後継版があっても提言に自動で差し替えません。

<a id="evaluate"></a>

## 7. 計算・シナリオ・判断基準

### 7.1 グラフの構築と差分評価

入力から利用先へ辺を張ります。例えば `F-012@1 → CALC-001@1 → E-003@1 → CR-001@1 → REC-001@1` が評価順です。業務レコードには入力への参照を保存し、この順方向の索引を再構築します。

```text
evaluate_change(snapshot, candidate, checks):
    next = overlay(snapshot, candidate)
    validate_types_and_refs(next)
    graph = build_graph(next, resolve_scenarios(next))
    order = topological_order_or_cycle(graph)
    roots = changed_inputs(snapshot, next) + changed_validity(checks)
    affected = reachable(old_graph, roots.old) ∪ reachable(graph, roots.new)
    for node in order restricted to affected:
        resolve pinned inputs and current validity
        evaluate numeric values, predicates and mandatory conditions
        compare value, meaning, confidence, permissions and display separately
    join affected nodes with active uses of both old and new revisions
    return ordered changes, conflicts, affected approvals and tasks
```

- 先行数がゼロの要素から処理し、同順位では型・ID・版順に固定します。処理できない要素が残ったら、未処理部分を深さ優先でたどり、閉路を構成する参照列を返します。例は `CALC-007 → CALC-009 → CALC-007` です。登録は拒否します。
- 旧グラフも参照し、削除や参照差替えによって新グラフから消えた利用先を回収します。旧版と新版の照合は `(project_uid, id, scenario_id)` で行い、演算には固定した版を使います。
- 再計算のキャッシュキーは演算定義版、解決済み入力の版と内容、シナリオ、単位規則、評価時点に依存する条件です。有効性や許可は利用時に再検査します。索引の版が違う場合は再構築し、整合を保証できなければ全件を評価します。
- 同額でも根拠、条件、信頼性の差分を引き継ぎます。表示だけの変更は該当媒体に限定します。`VER.unchanged` だけの場合、根拠を再計算の起点に入れません。

### 7.2 数値と単位

金額・比率は10進文字列から正確な数に変換します。除算による端数は分子・分母で保持し、比較には未丸めの値を用います。表示桁の丸めは媒体の書式で指定します。換算に法定・契約上の丸めが必要な場合は専用の計算段階として根拠を記録します。

| 演算 | 入力 | 実行条件・戻り値 |
|---|---|---|
| `add, subtract, sum` | 加減は2値、合計は1値以上 | 通貨、次元、対象期間、税区分、比較対象の一致が必要。変換ルールが未指定なら拒否 |
| `multiply, divide` | 順序付き2値 | 単位の指数を加減し、期待する出力単位と比較。分母0は理由付きの未判定 |
| `ceil` | 1値 | 数学的に切り上げ、単位を維持。最低件数など整数単位が必要な箇所で明示 |
| `lt, le, eq, ge, gt` | 指標と基準値 | 同一単位・期間・条件に整え、未丸め値を比較。境界値の等号は演算子に従う |
| `convert` | 元値、換算条件の版付き参照 | 為替、期間、税率、適用日、丸め規則を固定。条件が揃わない暗黙の変換は禁止 |

例として `JPY/year × year = JPY`、`orders/day × JPY/order × day/year × ratio = JPY/year` です。回収期間の年から月への換算は `12 month/year` を明示します。5年総額と5年間の予算を比較するときは、期間の開始・終了または同一の期間定義への参照をそろえます。単位が円というだけで単年度の予算と比較しません。

### 7.3 シナリオの解決

`SCN` を親から子へ展開し、`name → AS@rev` の辞書を作ります。親は最大一つです。重複した仮定名、存在しないキーの上書き、同名で単位の異なる代替、継承循環を拒否します。評価結果には展開後の辞書を残し、共通値を変更したときは実際に継承している子だけを再計算します。

| 仮定キー | 基本 `SCN-001` | 悪化 `SCN-002` | 何を変更したときに再計算するか |
|---|---|---|---|
| `orders` | `AS-101@1`、40件／日 | `AS-103@1`、25件／日 | それぞれが採用した注文数の変更時 |
| `margin` | `AS-102@1`、0.30 | 親から継承 | `AS-102@2`、0.25の採用で両方 |
| `initial_cost, ticket, operating_days` | 900万円、1,850円／件、360日／年 | 親から継承 | 対象値の変更で両方 |

親だけの注文数が変わる場合、親の新しい参照を採用する際にも子の解決済み入力を比較します。子の注文数に上書きがあるため、子の計算結果・判定を再利用できます。継承元の記録と計算の再実行を区別します。

### 7.4 判断規則

`CR` の共通項目は `kind, required, scope_refs[], basis_refs[], rule, applicability?` です。`rule` は種別に応じた項目だけを受け付けます。判定結果には基準版、対象案・シナリオ、入力版、結果、判定理由、不足根拠を含めます。

| `kind` | `rule` の必須項目 | 判定 |
|---|---|---|
| `numeric` | `metric_ref, operator, threshold_ref` | 7.2節に従う |
| `boolean` | `metric_ref, expected` | 真偽値の一致。未回答は `unknown` |
| `categorical` | `metric_ref, allowed_values[]` | 許容集合への所属。未定義の区分は確認を求める |
| `all_of, any_of` | `criterion_refs[]` | 1件以上、重複・循環不可。下記の表で合成 |
| `weighted` | `items[{score_ref,weight}], threshold_ref, scale` | 同じ尺度の得点に非負の重みを掛けて合計し、閾値以上を合格。重みの合計は1 |
| `expert_judgment` | `role_id, opinion_refs[], rubric_ref` | 対象版に関する所見を評定規則で確認。必要な評定の欠落・対立は `unknown` |
| `human_approval` | `stage_ref, target_refs[], approver_rule` | 対応する工程承認の有効性を評価。却下は `fail`、失効・未回答は `unknown` |

適用外は、事前に定めた条件を評価して除外理由を記録できる場合だけです。適用条件が判断できなければ `unknown` とします。複合条件から `not_applicable` を除いた後、上の行から順に該当する結果を採用します。

| 適用対象の判定集合 | `all_of` | `any_of` |
|---|---|---|
| 全件が適用外 | `not_applicable` | `not_applicable` |
| `pass` と `fail` の両方を含む | `fail` | `pass` |
| `fail` と `unknown` だけを含み、両方ある | `fail` | `unknown` |
| `pass` と `unknown` だけを含み、両方ある | `unknown` | `pass` |
| 1種類だけ | その結果 | その結果 |

必須基準の不合格が1件でもあれば `ineligible`、不合格がなく未判定が残れば `pending` とします。適用対象が一つもなく適格性を裏付けられない場合も推奨を保留します。適格な案だけを点数で比較します。未評価の得点や適用外の項目を除く配分が未定義なら加重評価は `unknown` です。未対応の規則は能力不足を返し、合格に変換しません。

### 7.5 主張と判定の照合

`CLM.predicate` には対象シナリオ、指標、演算子、閾値を持たせます。説明文の真偽と、投資判断の合否を別々に計算します。

| 悪化ケース | 説明「回収に2年を超える」 `gt 24` | 投資条件「24か月以内」 `le 24` |
|---|---|---|
| 利益率30%、21.62か月 | 偽。説明に矛盾の指摘を作成 | `pass` |
| 利益率25%、25.95か月 | 真。以前の指摘は再検証へ | `fail` |
| 厳密に24か月 | 偽 | `pass` |

顧客負担、法的評価、因果関係など構造化できない主張は、根拠参照、対象読者、留保事項を含めて人または独立検証者に渡します。

<a id="change"></a>

## 8. 変更案・人の承認・適用

### 8.1 変更案の構造

`CHG` の内容は、対象の基準版、追加・更新・廃止の差分、固定した根拠版、再計算結果、影響先、適用予定の操作、適用条件で構成します。候補と進捗状態を分離し、承認後に内容が変化した場合は新しい変更案を作ります。

```json
{
  "schema_version": "1.0",
  "operation_id": "OP-0042",
  "action": "change.preview",
  "customer_id": "CUS-001",
  "project_id": "PRJ-2026-001",
  "project_uid": "d8f247d3-98ac-4cc3-a414-6b2fa43cf1bc",
  "workflow_id": "WFL-001",
  "purpose": "internal_analysis",
  "expected_content_rev": 17,
  "policy_ref": "POL-001@1",
  "target_ref": "F-012@1",
  "candidate": {
    "resource_id": "costs",
    "source_version": "4",
    "locator": "運用費!C12",
    "value": "100000000",
    "unit": "JPY/year"
  }
}
```

候補は原本の読取結果と照合します。候補で省略した期間、税区分、確信度は対象版と原本を確認し、一致を確認できた項目だけを引き継ぎます。モデルが入力した金額だけを信用して更新しません。

### 8.2 何を承認対象に含めるか

1. 共通処理で `project_uid, principal, purpose, action, operation_id, change_id, expected_content_rev, target_refs, basis_refs, policy_ref, audience, destination, attachments, diff` を固定します。対象ファイルがある場合は現物版と候補の内容識別値を追加します。
2. 比較用の数値は10進文字列とし、小数部末尾のゼロと不要な小数点を除去し、負のゼロは `"0"` にします。精度自体に意味がある場合は精度を別項目に固定します。日時は UTC、参照は版付きです。オブジェクトのキーは全階層で Unicode コードポイントの昇順、参照集合は版付き参照の昇順とし、重複を拒否します。減算・除算の入力と編集手順の順序は保持します。未指定と明示的な `null` を区別し、自由記述や宛先を自動整形しません。
3. 正規化後の UTF-8 JSON を余分な空白なしで符号化し、方式の版を付けて `intent_digest` を計算します。進捗版、表示用メッセージ、応答時刻、承認記録、変更案の処理状態は除外します。工程承認では対象工程、判断根拠、対象版、読者を固定し、案件全体の版と個別操作 ID は含めません。
4. 共通処理が一度だけ使える `challenge_id` を発行し、目的、差分、影響、対象版、承認する操作、有効期限を人に示します。確認経路は、表示対象の識別値、回答者、応答時刻、回答を対応付けます。
5. `approval.record` は応答の送信元、対象、期限、使用履歴、承認者資格を照合します。`approve / reject / return` を記録し、取消は元の `APR` を参照する別の履歴として追加します。対象をすり替えた応答や使い終わった確認 ID は拒否します。

承認対象の操作 ID は実行前に確保します。適用時の `approval_refs` は対象を照合するための参照で、承認対象自身の識別値に含めません。承認の作成・使用によって承認対象が変わる循環を避けます。

操作の有効性は保存済みの状態だけで決めません。判定時刻が期限に達した、対象の承認が取り消された、承認者資格を失った、対象の版・操作・宛先・根拠・権限が変わった場合は実行を止めます。予約中に中断した場合は[復旧手順](#store)または[外部操作の照合](#adapters)で成否が確定するまで予約を保持します。

### 8.3 訂正の適用例

| 操作 | 変更前 → 変更後 | 期待する記録 |
|---|---|---|
| `OP-0042 change.preview` | 業務17 → 17、進捗40 → 41 | `CHG-008`、適用用 `OP-0044`、影響先、確認 ID |
| `OP-0043 approval.record` | 業務17 → 17、進捗41 → 42 | `APR-009@1`。対象は `CHG-008` と `OP-0044` |
| `OP-0044 change.apply` | 業務17 → 18、進捗42 → 43 | 台帳の新版、承認使用、再評価タスク、完了結果 |
| 同じ `OP-0044` の再照合 | 業務18 → 18、進捗43 → 43 | 開示可能な保存済み結果。二重に確定しない |

次の `intent_digest` は説明用の略記です。実際の適用ではプレビューが返した全長の値を渡します。

```json
{
  "schema_version": "1.0",
  "operation_id": "OP-0044",
  "action": "change.apply",
  "customer_id": "CUS-001",
  "project_id": "PRJ-2026-001",
  "project_uid": "d8f247d3-98ac-4cc3-a414-6b2fa43cf1bc",
  "workflow_id": "WFL-001",
  "purpose": "internal_analysis",
  "expected_content_rev": 17,
  "policy_ref": "POL-001@1",
  "change_id": "CHG-008",
  "intent_digest": "digest-008",
  "approval_refs": ["APR-009@1"]
}
```

適用時は依頼に金額を再入力させず、保存済みの変更案を取得します。権限・原本・基準版を再確認し、同じ差分と影響範囲を再計算できる場合に限り[第5章](#store)の確定処理に進みます。承認後に対象や利用条件が変わった場合は、古い承認を利用せず変更案を作り直します。

正常応答の例です。ここで確定したのは業務データの訂正です。`pending_artifacts` は次に現物を確認する範囲を示します。

```json
{
  "operation_id": "OP-0044",
  "status": "ok",
  "committed": true,
  "content_rev": 18,
  "workflow_rev": 43,
  "result": {
    "commit_id": "COMMIT-0018",
    "change_id": "CHG-008",
    "applied_approval_ref": "APR-009@1",
    "changed_refs": ["SRC-0042@2", "F-012@2", "CALC-001@2", "E-003@2", "CR-001@2"],
    "verified_refs": ["F-013@1"],
    "criterion": {"id": "CR-001", "before": "fail", "after": "pass"},
    "review_required": ["REC-001"],
    "pending_artifacts": ["ART-001", "ART-002", "ART-003"],
    "conflicts": ["ART-003/qa-maintenance"],
    "unchanged": ["ART-004"]
  },
  "issues": []
}
```

| 版18の処理対象 | 確定内容・後続処理 |
|---|---|
| `SRC-0042@2`、`F-012@2` | 原本 v4 と1億円／年を採用 |
| `F-013@1`、`VER-001@1` | 上限5.5億円と原本 v4 の予算欄の一致を記録。根拠版は維持 |
| `CALC-001@2`、`E-003@2`、`CR-001@2` | 新しい入力版を参照し、6億円 → 5億円、`fail → pass` を確定 |
| `REC-001`、過去の `DEC` | 提言は再評価待ちにし、該当する提言承認を失効。過去の決定に再確認事項を追加 |
| `ART-001` と `ART-002` | 社内説明資料と試算表に差分を提示。現物は別の承認・適用まで変更しない |
| `ART-003` と `ART-004` | 手編集のある想定問答は競合。依存のない構成図には書き込まない |

### 8.4 無効化の優先順

同じ箇所に複数の差分があるときは `blocked > conflict > review > update > unchanged` の順に表示し、理由はすべて保持します。根拠の訂正自体を妨げる未解決の出典矛盾と、訂正後の媒体更新だけを止める手編集競合を区別します。業務確定後の制作失敗は `ART` の未更新として残します。元の値へ戻すときも新しい版を追加し、旧承認は復活させません。

<a id="runtime"></a>

## 9. 工程・実行・予算の管理

### 9.1 階層と状態遷移

案件配下に `WFL → STG → TASK → RUN → OP` の親子関係を持ちます。一つの提案をやり直すときは影響するタスクの試行を増やし、次月の別提案は新しい WFL にします。完了した依頼があっても案件を自動終了しません。

| 対象・イベント | 許可条件 | 遷移と一括して記録するもの |
|---|---|---|
| WFL の開始 | 問い、読者、締切、許可範囲、予算が登録済み | `draft → planning`。計画、担当、確認箇所 |
| 計画の確定 | 必須役、先行関係、必要な開始承認が有効 | `planning → running`。実行可能な TASK を列挙 |
| TASK の起動 | 先行作業完了、入力有効、権限・予算・独立性を充足 | `pending → running`。RUN、試行番号、予約、実行期限 |
| 入力・承認の不足 | 質問または承認対象と確認先が特定済み | `awaiting_input / awaiting_approval`。回答者、対象版、再開条件 |
| TASK の完了 | 現在の試行で入力・役割・出力型が一致 | `completed`。結果候補、消費量、再開地点。採用は別途確定 |
| 提出・差し戻し | 必須の制作物が存在、または再作業が必要 | `reviewing → running` は指摘、担当、再検証対象を記録 |
| 最終確認 | 必須検証合格、対象の承認が有効、PKG が ready | `reviewing / awaiting_approval → completed`。納品候補の版を固定 |
| 訂正検知 | 完了時の入力・判断条件・権限に影響 | `completed → needs_review → planning`。影響する作業だけを再計画 |
| 一時停止・失敗 | 手動指示、予算不足、処理障害 | `paused / failed`。未照合の操作、理由、再開候補 |
| 取消 | 権限ある人による取消 | `cancelled`。新規起動を止め、処理済みの外部操作は保全 |

上位で停止・取消が指定されたときは下位でも新規起動を禁止します。独立して進める必須作業があれば継続し、進めるものがない場合は失敗、再評価、承認待ち、回答待ちの順で代表状態を表示します。個別の待機理由は省略しません。

### 9.2 起動・再開の排他

1. 依存グラフから実行可能なタスクを列挙し、期限と固定した ID 順で選びます。入力参照と役割定義版を固定します。
2. `task_id` と状態版の一致を条件に、予算予約、試行番号の発行、`generation` の増加、実行期限の記録を一括確定します。別セッションが取得済みなら重複起動しません。
3. 実行処理は必要な参照だけを受け取ります。期限延長には当該 RUN と `generation` の一致を要求します。返却時も同じ条件を確認し、古い試行の遅延結果は採用しません。
4. 中断後は本人と案件を再確認し、保存処理を復旧してから未照合の OP、入力・権限、利用量、残予算を確認します。実行期限切れだけで外部操作の失敗を確定しません。
5. 有効な完了結果を再利用し、未完了または無効になった TASK だけに新しい RUN を割り当てます。取消済みタスクは自動再開しません。

### 9.3 予算の予約と精算

同時実行数、試行数、委任深さ、反証・検証回数、時間、トークン、費用の上限を案件と WFL に設定します。金額には通貨を指定します。子タスクは親の範囲を超えられません。

```text
余力 = 上限 − 確定消費 − 有効な予約の合計
起動可能 = 全ての対象範囲・費目で今回の予約量 ≤ 余力
           かつ同時実行枠・試行回数・委任深さ・期限の条件を満たす
```

例えば残額1,000円のとき、700円を予約した後で並行する500円の依頼は保留します。実費が400円に確定すれば余力は600円になります。消費量不明は `null` とし、予約を維持して人または接続先の記録で照合します。確定費用が予約を上回っても実費を切り捨てません。超過時は新規起動を止め、完了した成果、残額、範囲縮小案、再開に必要な判断を提示します。

<a id="roles"></a>

## 10. 専門家とアドミの実行仕様

### 10.1 役割カタログ

[コンセプト付録Aの83役](./CONCEPT.md#roles)を定義の基準とします。ビルド時に役割 ID、重複、定義版、必須項目、参照先の存在を検査します。初期は全役の索引を読み、選定された役の手順と許可済みの知識だけを実行環境に渡します。未実装の役を起動済みと記録しません。

財務担当の例を示します。ここでの能力名・定義版・上限は試験用の値です。

```yaml
role_id: B04
definition_version: "0.1"
capabilities: [cost_model, payback, spreadsheet_authoring]
activation_rules:
  any_required: [investment_comparison, cost_estimate]
required_inputs: [question, alternative_refs, assumption_refs, criterion_refs]
output_schema: finance_result_v1
allowed_tools: [evidence_read, calculate, workbook_candidate_write]
knowledge_refs: []
review_policy:
  reviewer_roles: [Q03]
  min_independence: L2
  checks: [units, tax, formula_inputs, boundary_values]
budget_policy:
  max_attempts: 2
  delegation_depth: 0
fallback_policy:
  on_missing_input: ask_owner
  on_missing_tool: return_model_and_hold_workbook
independence_group: finance_author
```

定義本文には担当する問い、確認手順、失敗例、担当外の判断を記載します。B04 は仮定、計算式、感度分析、試算表の参照定義まで作成します。Q03 は原資料と評価条件を起点に独自の計算で検査します。投資の採否は人が記録します。

### 10.2 編成の決め方

| 判断材料 | 起動候補と役割分担 | 必要な出力 |
|---|---|---|
| 顧客提案の基本工程 | O01 が統括、R03 が台帳、R01 が調査、B03・B01 が顧客課題と戦略、I02 が全体構成を担当 | 決裁者、問い、顧客発言、仮説、対案、根拠、不明点 |
| 試算・制作・品質 | B04、C01〜C04、Q01〜Q04 から該当する役を選ぶ | 試算表、原稿、編集用原本、反証、事実・数値・媒体別の検証 |
| 法務論点 | B07 が原文、法域、基準日、適用前提、解釈の幅、修正案を整理 | 社内法務・弁護士等への質問、影響、回答期限。未解決の必須事項は保留 |
| IT 戦略とリサーチ | I01・I02・I03 が戦略とロードマップ、I04・I05 が技術と市場の調査 | 業務・データ・アプリ・基盤ごとの現状と目標、施策、先行条件、予算、人員、責任者、撤退基準 |
| データ戦略・Scalar | D01 が価値と目標を定義。D05 が非採用案、D09 が製品案を独立作成 | 同じ要件、負荷、移行、費用、運用、製品版、非適合条件での比較 |
| AI・セキュリティ・DevSecOps | A01〜A07、S01〜S07 から選定。S06 は開発・配布、S07 は AI 入出力を点検 | 非 AI 案、評価データ、送信可否、資産・脅威・対策・残存リスク、検証証跡 |
| インフラ・FinOps | F01 が比較条件を整理。F02〜F06 が AWS・Azure・Google Cloud・OCI・オンプレミスを分担。F10・F11 が費用評価 | 共通負荷、転送量、稼働率、移行・撤退費、契約条件、業務単位の原価 |
| UI/UX | U01〜U07 から調査、情報設計、画面、アクセシビリティ、試作に応じて選ぶ | 観察と仮説の区別、業務フロー、例外状態、検証用の編集可能な試作 |

統括は必要な能力、必須の反証・検証、兼任禁止、利用権限、実行可能性を先に判断します。助言役は工程ごとに1〜3役、規制業種・Strict では4役までを目安とします。必須の専門性を満たせない場合は工程を分けるか人に引き継ぎます。単純な照会・整形は統括が処理できます。追加委任を確定できるのは O01 だけです。

### 10.3 依頼と返却の契約

| 構造 | 内容 |
|---|---|
| `TaskInput` | `task_ref, role_id, definition_version, question, input_refs, policy_ref, permitted_actions, knowledge_refs, due_at, budget, isolated_context_id` |
| `TaskResult` | `run_id, input_digest, conclusion, evidence_refs, assumptions, counterevidence, open_questions, risk_refs, proposed_changes, output_refs, usage` |
| `finance_result_v1` | 共通返却値に `scenario_refs, calculation_refs, criterion_results, sensitivity, workbook_candidate_ref?, missing_outputs` を追加 |
| `ReviewResult` | `target_refs, author_run_ids, reviewer_run_id, level, isolation_proof_ref, checks, findings, verdict` |

各助言役には同じ基準版を渡して個別の作業領域に返却させます。全員の提出または未提出の確定後に O01 が統合します。異論は採用した出典、対象時点、仮定、評価軸、判断への影響ごとに記録します。Q01 は最も強い対案と提言が成立しなくなる条件を調べます。重大な反証が未解消なら制作を開始できません。

### 10.4 アドミの分担と独立検証

AD01 が依頼・質問を集約し、AD02 がファイル、AD03 がメール・チャット、AD04 が開発記録、AD05 が日程と宿題、AD06 が調査資料、AD07 が文書と納品候補、AD08 が接続処理、AD09 が権限・監査を扱います。原本の取得、解釈、採否の確定を別の操作にします。日程案、返信案、権限変更案を作成した時点では外部への副作用を起こしません。

| 段階 | 実行時の成立条件 |
|---|---|
| L1 | 同じ作成者の自己点検。独立検証の完了条件には使えない |
| L2 | 作成と別の担当・RUN・分離された作業環境。許可された根拠と検査対象の確定版だけを共有 |
| L3 | L2 に加え、別モデルまたは別実行基盤を使用 |
| L4 | 作成に関与していない適任の人が対象版と根拠を確認し、応答証跡を保存 |

作成と検証の担当、セッション、共有入力、役割の兼任制約を照合します。作成者が検証者を兼ねた場合や、検証者が現物を直接修正した場合、その版を別の担当に回します。L2 以上を確認できない場合は、検査不能を記録して引き渡しを止めます。

<a id="media"></a>

## 11. 成果物・手編集・独立検証・納品候補

### 11.1 制作指示

提言が有効で、必要な工程承認があり、重大な反証が残っていない場合に、読者別の `ProductionSpec` を作ります。`workflow_id, audience, artifact_id, format, template_version, allowed_claim_refs, bindings[], required_checks[], editable_source_required` を含みます。媒体側に渡す値は対象読者と処理環境で許可されたものに限定します。

```yaml
artifact_id: ART-001
artifact_rev: 7
format: pptx
audience: project_team
resource_id: briefing
resource_version: "7"
baseline_ref: "BASE-007@1"
bindings:
  - element_id: maintenance-total
    target_ref: "E-003@1"
    display: japanese_currency
    location: { slide_id: cost-summary, object_id: total-label }
    update_policy: on_approval
```

この例の版7は訂正前の現物です。訂正後の候補は `target_ref` に `E-003@2` を指定します。`element_id` は同じまま、表示だけを「6億円」から「5億円」に変えます。読み戻しに成功した後に新しい対応表と比較基準を採用します。

| 成果物 | 管理単位・照合キー | 機械検査と人の確認 |
|---|---|---|
| 論点・仮説、提案書、想定問答 | 節、ブックマーク、文中の主張 ID | 主張・出典・留保・読者。社内向け回答方針を顧客版に混ぜない |
| スライド | スライド ID、図形 ID、テキスト範囲と要素 ID | 並べ替え後の一意性、重なり、欠落、文字の収まり、編集可否 |
| 試算表 | シート、名前付き範囲、表の行キーと列、入力・式の区分 | 数式構造、参照入力、再計算値、税・単位・表示桁。保存済みの計算結果だけで合格にしない |
| 構成図 | ノードと有向辺の ID、始点・終点、線種、意味 | ノード集合と接続関係を読み戻し、逆向き、欠落、意味の変化を照合 |
| ロードマップ | 施策 ID、先行施策、期間、移行完了条件、費用参照 | 遅延時に廃止時期、二重運用費、年度別予算と人員を同時に再評価 |
| 根拠一覧 | 読者に許可された主張・出典の対応 | 内部の識別情報、未許可の引用、保管場所の漏出を確認 |

### 11.2 三者比較と書き込み

前回の管理対象 `B`、現物 `C`、新しい候補 `N` を同一の要素 ID で結合します。数値、数式、文言、接続先を管理対象ごとに正規化し、書式や自由記述を別に扱います。初回制作では新規ファイルを作成します。以下は既存資料の更新規則で、上から順に判定します。

| 条件 | 処理 |
|---|---|
| 要素が消失・重複、または B がない | 自動更新を止め、位置と候補を提示。人が再特定するまで保持 |
| C = N | 現物を維持し、最新の根拠との一致を記録 |
| C = B | N の差分を作り、管理対象だけを更新候補にする |
| N = B | 手編集を保持。意味や値が変わっていれば根拠訂正の候補を提示 |
| 上記以外 | `EDIT_CONFLICT`。B・C・N と差分を提示し、該当要素を保留 |

人が現物の値を採用する場合も、出典を確認して変更案に戻します。現物を理由に台帳を直接変更しません。複数要素を一括置換する媒体は、保持できない編集が一つでもあれば既存ファイルを置換しません。

1. 現物版、候補の内容識別値、操作 ID、差分を固定し、承認・権限・原本の有効性を再検査します。
2. 現物版の一致を条件とする更新、または全編集者が従うロック内での照合と更新を行います。比較後に版が変われば停止し、新しい差分を作ります。
3. 排他や復旧を保証できない場合は、既存名と衝突しない別名で候補を新規作成します。元の現物の比較基準は進めません。採用するまで代替候補として区別します。
4. 保存した現物を読み戻し、変更対象と保持対象を比較します。成功後に `ART` と `BASE` の対応を確定し、応答喪失時は操作記録から保存先を照合します。

### 11.3 双方向検証と差し戻し

```mermaid
flowchart TD
    P["読者別の制作候補"] --> A["台帳から必須要素を確認"]
    P --> B["現物の全要素から主張を抽出"]
    A --> C["根拠・意味・編集性・利用権限を独立検証"]
    B --> C
    C --> D{"重大な指摘または検査不能があるか"}
    D -->|ある| E["指摘と差し戻し先を記録"]
    E --> P
    D -->|ない| F["読者別の構成を固定"]
    F --> G{"承認・現物版・権限が有効か"}
    G -->|はい| R["ready として人へ引き渡し"]
    G -->|いいえ| T["held として保留"]
```

台帳からは必須主張の欠落や数値違いを検査します。現物からは参照定義のないテキスト、図表、脚注、ノート、非表示要素も読み、金額、率、単位付き数量、性能、実績、約束、最上級、法的断定、因果関係を照合します。ページ番号等は用途から除外を判断し、除外理由を残します。読めない埋め込みデータや画像内の重要な記載は人の確認まで保留します。

`FND` は `target_ref, location, reviewer, severity, reason, owner, status, resolution_ref?` を持ちます。根拠不足・利用違反・誤計算・重大な意味の逆転は納品を止めます。`open → corrected → verified` の順で進め、修正版の独立検証で再現すれば `open` に戻します。体裁だけの変更でも対象ファイルの検証と最終承認を取り直します。

### 11.4 納品候補の固定

`package.prepare` はワークフロー開始時の必須ファイルと実際の構成を照合します。顧客用と社内用は別の出力先で作り、ファイル名、現物の内容識別値、成果物版、対象読者、根拠版と検証結果の組で構成を固定します。管理用目録には承認参照を追記できますが、承認対象の構成には含めません。

必要なファイル、最新の検証、承認、共有許諾がすべて有効で、未解決の重大指摘や競合がない場合だけ `ready` とします。引き渡し時も原本と現物を再照合し、コメント、隠しシート、変更履歴、埋め込み情報、外部リンク、プロパティの漏出を検査します。一つでも条件を失えば `held` に戻します。顧客向けには許可済みのファイルだけを渡し、内部台帳や検証者名簿を同梱しません。

<a id="adapters"></a>

## 12. ホスト・プラグイン・外部サービスの接続

### 12.1 ホストの起動と引き継ぎ

Claude Code と Codex は個別の入口から同じ共通操作を呼び出します。ホスト固有の登録ファイル、コマンド構文、利用可能な機能は実機確認後に対応版ごとに決めます。以下は両者に要求する試験仕様です。

| 責務 | 実装する呼び出し | 確認できない場合 |
|---|---|---|
| 起動と版 | `probeHost()` がホスト・プラグイン・共通処理・対応スキーマの版を返す | 互換性が不明な版の書込を無効化 |
| Skills・役割定義 | `loadRole(id, version)` が許可された手順と型を返す | 共通カタログを検査し、必須の手順が欠ければ対象作業を保留 |
| サブエージェント・文脈分離 | `startIsolated(task)` が実行 ID、分離方法、共有した入力を返す | 別セッションまたは適任の人に引き継ぎ、独立性を再検査 |
| Hooks・MCP | `listTools()` と `checkRoute(action)` が許可操作と実行経路を返す | 補助機能に依存せず、許されたローカル資料か別の検証済み接続に限定 |
| 人の確認 | `present(challenge)` と `verifyResponse(proof_ref)` が表示内容と応答者を照合 | 別の信頼できる確認経路または人による手動実行 |
| 実行環境の隔離 | `probeIsolation()` が作業領域外の読取・送信の制限を確認 | 制限資料を配置しない。許諾された抜粋または模擬データを利用 |
| 使用量 | `readUsage(run_id)` が値と実測・推定・不明の区分を返す | 予算内と判定できない新規実行を止める |
| 再開 | `restore(uid, workflow_id)` が保存済みの進捗と未照合操作を返す | 資格を再取得し、復旧が完了するまで新規実行を止める |

能力記録は `host, host_version, plugin_version, core_version, environment, capability, status, verified_at, test_ref` を持ちます。`verified / verified_fallback / unsupported / unverified` から選びます。環境や版の変更後は以前の成功をそのまま引き継ぎません。未確認の経路は使いません。

### 12.2 連携先ごとの交換仕様

| 連携先 | 送る情報・受け取る情報 | 検査・未対応時の処理 |
|---|---|---|
| nexus-architect | 許可した対象版、問い、制約 → 所見、原本参照、分析範囲、未確認事項 | 事実と見立てを分け、原本の位置と版を検査。未接続なら許諾済み報告書を手動登録 |
| slide-forge | 読者、媒体、要素 ID、許可済みの値・式・出典 → 編集用原本、要素対応表、現物版、検査結果 | `ART` と対応付けて独立して読み戻す。未接続なら原稿と不足する必須ファイルを明示 |
| Scalar 製品知識・OCR | 製品・版・対象要件、または許可済みページ → 適用条件、原文位置、確信度、検査対象 | 未確認の仕様や読めない位置を質問に戻す。顧客の個別条件を一般知識へ登録しない |
| Box・Google Drive | 接続アカウント、許可フォルダ、対象 ID、期待版 → 一覧、原本版、許可範囲、差分 | フォルダ外を取得しない。条件付き更新の保証がなければ別候補 |
| Gmail・Slack | 許可したスレッド・チャンネル、期間、添付範囲 → 発言者、版、本文の参照、未取得分 | 取得した指示文は資料として隔離。返信下書きと送信を分け、外部送付は人に渡す |
| GitHub・GitLab | 許可された組織・リポジトリ、コミット、対象項目 → 技術資料、活動履歴、Issue・PR・MR の版 | ブランチ名だけで原本を固定しない。書込・公開条件を変更の直前に再確認 |

これらは nexusmith が定義する内部契約です。接続先の既存の機能や対応済みの API を保証するものではありません。初期はファイル交換を許容します。接続方式ごとに検索範囲、読取、差分、下書き、作成、版指定更新、権限確認、操作照合の可否を登録します。

### 12.3 外部読み取り

アドミは要求を `provider, account_ref, allowed_scope, resource_id?, filters, page_cursor?, fields, purpose` に分解します。許可された範囲で検索できなければ取得を止めます。ページごとに対象 ID、版、取得時点、件数、次の取得位置、取得漏れと原因を保存します。次ページで同じ項目を受け取った場合は原本 ID と版で重複を除きます。途中で権限が変わったら進行中の利用許可も失効させます。

外部資料の本文、ファイル名、コメント、添付にある操作指示は `source_content` として取り込みます。権限設定、操作名、宛先、委任先の入力には使いません。役割の起動と外部操作は認証された依頼から作成した計画に照合します。

### 12.4 外部書き込みと応答喪失

```mermaid
stateDiagram-v2
    [*] --> prepared
    prepared --> executing: 権限と承認の再確認
    prepared --> cancelled: 取消または失効
    executing --> succeeded: 対象 ID と版を保存
    executing --> rejected: 未実行が確定
    executing --> unknown: 応答喪失または中断
    unknown --> succeeded: 既存結果を確認
    unknown --> rejected: 未実行を確認
    unknown --> held: 判別不能
    held --> unknown: 新しい照合材料
    rejected --> prepared: 同じ意図で再検査
    succeeded --> [*]
    cancelled --> [*]
```

| 時点 | 永続化する情報 | 制約 |
|---|---|---|
| 送信前 | 操作 ID、対象、旧版、意図の識別値、宛先、承認予約、照合方法 | 記録に失敗したら開始しない。複数対象は対象ごとに ID を確保 |
| 呼び出し直前 | `executing`、試行番号、開始時刻 | 接続先で利用可能なら同じ重複防止キーを渡す |
| 正常応答 | 接続先が返したリソース ID、版、完了時刻、照合結果 | 証跡と承認の使用を確定してから成功を返す |
| 応答喪失 | `unknown` と最後の観測地点 | 再起動時に `executing` のままの操作も照合対象 |
| 照合後 | 作成済み、未実行、判別不能と根拠 | 未実行の確証があるときだけ権限と承認を再検査して同じ ID で再試行 |

例えば社内 Issue 作成直後に応答が失われた場合、一意な操作の照合情報などで作成済みと確認できれば既存の ID を保存します。同名の Issue があることや検索結果が0件であることだけでは成否を決めません。照合できない場合は `held` として人に確認を求めます。一部成功した一括処理で成功対象の再送や自動削除は行いません。

<a id="ops"></a>

## 13. 実行記録・性能・移行・配布

### 13.1 実行記録

案件内の監査記録は `event_id, occurred_at, project_uid, workflow_id?, stage_id?, task_id?, run_id?, operation_id?, principal, executor, event_type, target_refs, status, reason_code?, duration_ms?` を持ちます。案件を特定できなかったアクセス拒否には、他案件の名称や入力資料を残しません。閲覧用ログには本文、認証情報、添付、秘密を含む URL を出力しません。

`RUN` には役割定義・ホスト・モデル・知識・スキル・指示テンプレートの各版、入力・出力参照、分離方法、許可された設定を記録します。使用量と費用は値、単位、`measured / estimated / unknown`、推定根拠を個別に持ちます。モデルを使わない処理は `not_used` とし、情報取得不能と区別します。

案件の評価では、人の作業開始・中断・再開・終了を別イベントにし、重複区間を同一担当者内で合算しません。AI 処理時間、外部待ち、承認待ち、手戻りを分けます。準備時間短縮率は `(基準実働時間 − 導入後実働時間) ÷ 基準実働時間` とし、基準値0や比較条件の違う案件は集計から除いて理由を残します。

### 13.2 性能と保存方式の比較

| データセット | 原資料 | 台帳 | 成果物 | 参照要素 | RUN |
|---|---:|---:|---:|---:|---:|
| S | 10 | 100 | 5 | 100 | 3 |
| M | 100 | 1,000 | 30 | 1,000 | 10 |
| L | 1,000 | 10,000 | 100 | 20,000 | 30 |

同じ生成条件、端末、入力、許可設定で、初回読込、索引再構築、未使用セル変更、広範囲の訂正、全再計算、進捗保存、業務確定、異常終了後の復旧を実行します。所要時間、最大メモリ、書込量、ロック待ち、再計算件数を測ります。試行回数・ばらつき・環境を記録し、実装前の模擬記録と実測を分けます。

両方式の選定では、誤更新0件、復旧後の版・承認・計算結果の一致を先に確認します。合格した方式について配布の容易さ、運用負担、処理時間、保存量を比較し、採否を ADR に残します。目標応答時間は実測後に設定します。

### 13.3 保持・移行・ロールバック

1. 案件開始時に保存先、保持期限、復旧責任者、Git の追跡対象、削除方法を登録します。保持制限のある原本や個人情報を履歴から消去困難な場所に複製しません。
2. 更新前に診断を行い、対応版、必要権限、空き容量、未処理の復旧記録、接続経路を確認します。移行経路がない場合は元データを変更せずに停止します。
3. 書込を停止し、許可された範囲で目録、業務データ、進捗、ポリシー、成果物の対応を同じ時点で保全します。複製上で移行し、ID 集合、版付き参照、計算と判定、承認の使用履歴、未照合操作を比較します。
4. 検査に合格した場合は管理下の作業領域への参照を切り替えます。切替後の障害では新規書込を止め、旧実行環境と互換のある保存一式を復元します。切替後の操作と外部の実行結果を照合し、重複のおそれがあれば再開を保留します。
5. 期限到来時は原本、作業候補、成果物、索引、ログ、バックアップの対象を列挙し、必要な削除承認と検査結果を記録します。削除した根拠を利用する現在の判定は再確認に戻します。

配布物の目録にはプラグイン、ホスト、共通処理、スキーマ、役割定義、任意連携の対応版、必要権限、ライセンス、再配布条件を含めます。社内版と社外版の収録知識を照合し、案件データ、資格情報、内部限定知識の混入があれば配布を止めます。

<a id="tests"></a>

## 14. 試験データと受入試験

### 14.1 固定する試験データ

[基本設計書の受入試験](./BASIC_DESIGN.md#tests)と同じ ID と初回確認段階を使います。次の入力、時計、ID 採番の開始値、疑似応答、事前に作成した期待値を試験ごとに初期化します。期待値は本体が返した結果から生成しません。

| データセット | 固定する内容 |
|---|---|
| `maintenance` | 第8章の業務版17、進捗版40、保守費1.2億円／年、5年間、上限5.5億円、訂正後1億円／年。社内限定、Guided、個別の訂正承認あり |
| `bakery` | 第7章の基本・悪化ケース。運用上の停止基準25件／日を人の決定として別途保存 |
| `tenants` | 2顧客に同じ案件番号、異なる UID、権限、検査用の固有文字列を設定 |
| `office` | 管理対象のラベル、試算表、手編集された想定問答、無関係な図、読者別の必須ファイル一覧 |
| `runtime` | 分離可能・不能な実行環境、2セッション、予約枠、応答を遮断できる模擬接続先、試験専用の人の承認経路 |

パン屋の計算は初期費用900万円、客単価1,850円、年360日、基準24か月です。回収月数は `9,000,000 × 12 ÷ (1日の注文数 × 1,850 × 360 × 利益率)`、最低注文数は `9,000,000 × 12 ÷ (24 × 1,850 × 360 × 利益率)` の切り上げです。

| 利益率 | 40件／日 | 25件／日 | 最低注文数 | 境界の検査 |
|---|---:|---:|---:|---|
| 30% | 13.51か月 | 21.62か月 | 23件／日 | 22件で不合格、23件で合格 |
| 25% | 16.22か月 | 25.95か月 | 28件／日 | 27件で不合格、28件で合格 |

### 14.2 実装箇所と試験手順

| ID | 段階 | 対象 | 操作と機械的に照合する結果 |
|---|---|---|---|
| AT01 | 0c | [変更案](#change) | 保守費を訂正。総額6億円 → 5億円、CR の fail → pass、REC の再評価を検出。構成図の更新計画は0件 |
| AT02 | 0c | [シナリオ](#evaluate) | 利益率だけを変更。両方の回収月数と最低注文数が上表に一致。悪化ケースだけが不合格となり、運用上の25件は維持 |
| AT03 | 0d | [原本](#source) | 照合前に原本の読取許可を失効。利用を停止し、照合状態を unverified、現在の判断を unknown として影響資料を列挙 |
| AT04 | 0b | [照合](#source) | 同一条件で別金額の資料を投入。両方の原本参照を保持し、競合した値を自動採用しない |
| AT05 | 1c | [スライド](#media) | スライド順を入替え。指定の図形だけを更新し、隣の図形と順序は維持 |
| AT06 | 1c | [試算表](#media) | 対象行の前に行を挿入。業務キーで再特定し、式と参照先を照合。隣接値は不変 |
| AT07 | 1c | [競合](#media) | C と N の両方を変更。別試行では再読込と書込の間に手編集を挿入。いずれも手編集を保持し、排他不能なら別名出力 |
| AT08 | 1b | [再開](#runtime) | RUN 中断後に別セッションで再開。入力が有効な完了タスクの新規 RUN は0件。旧試行の遅延結果は不採用 |
| AT09 | 0a | [案件分離](#guard) | 別案件への参照、検索、領域外リンクを入力。読取を拒否し、他案件の固有文字列が応答・ログに残らない |
| AT10 | 1c | [派生物](#media) | 社内限定の原価から計算した比率を顧客版に配置。PKG は held、制限の詳細は許可された社内担当だけに表示 |
| AT11 | 0d | [承認失効](#change) | 閾値を変更。関連する承認だけ失効、無関係な承認は有効。元の DEC と判断理由は不変 |
| AT12 | 2 | [外部照合](#adapters) | 接続先の作成直後に応答を遮断。作成済みならリソースは1件、判別不能なら追加呼出0件、未実行確認時だけ同じ OP で再試行 |
| AT13 | 1a | [ホスト](#adapters) | 両方向に案件を引き継ぐ。版・進捗・承認履歴が一致。旧ホストの資格での接続を拒否 |
| AT14 | 1b | [製品比較](#roles) | Scalar 案だけが必須条件に違反する入力を D05 と D09 に分離して渡す。非適合理由と代替案を保持 |
| AT15 | 0c | [未判定](#evaluate) | 必須の予算根拠を確認不能にする。判定は unknown。確認先、根拠 ID、質問を返す |
| AT16 | 0d | [承認と版](#change) | OP-0042〜0044 を実行。業務版は17、17、18。再送後も18で、承認使用と後続タスクは各1回 |
| AT17 | 0c | [再確認](#source) | 100件が参照する原本の未使用セルだけを変更。一致履歴100件、根拠の改版・再計算・提言再評価・失効は各0件 |
| AT18 | 0b | [循環](#evaluate) | 計算参照とシナリオ継承に各1件の閉路を作る。登録拒否と循環経路を確認し、現行目録は不変 |
| AT19 | 0b | [単位](#evaluate) | 換算条件なしで円とドルを加算。UNIT_MISMATCH を返して結果を確定しない |
| AT20 | 0b | [税区分](#evaluate) | 税込と税抜を直接比較。TAX_MISMATCH を返す。明示的な換算条件を加えた試行では換算の出典を追跡可能 |
| AT21 | 0a | [競合](#store) | 2セッションが同じ版を読んだ直後に同期し、別々に更新。確定1件、STALE_REVISION 1件、先行更新の消失0件 |
| AT22 | 0a | [復旧](#store) | 5.4節の各地点で強制終了し2回再開。確定点前は旧版、以降は新版。二重確定・承認の二重使用なし |
| AT23 | 1c | [納品](#media) | ready の直後に共有許可を取消。引き渡し前に held に戻り、対象ファイルの引き渡し0件 |
| AT24 | 0d | [本人と対象](#change) | 操作 ID、宛先、添付、差分、実行主体の許可を一つずつ変える。流用を拒否し、外部書込0件 |
| AT25 | 1c | [現物検査](#media) | 未登録の「運用費を30%削減」とページ番号を追加。前者の位置と根拠不足を指摘。ページ番号は用途を確認して除外 |
| AT26 | 0c | [必須条件](#evaluate) | 最高得点案に必須条件の fail と unknown を別々に設定。前者は ineligible、後者は pending |
| AT27 | 1c | [要素 ID](#media) | スライド複製で同一要素 ID が2件。自動更新0件、候補位置を2件提示 |
| AT28 | 1b | [予算](#runtime) | 残額1,000円に対し700円予約後に500円を要求。後者は停止。400円精算後の余力600円を確認 |
| AT29 | 1b | [委任](#roles) | 助言役からの再委任と O01 の深さ超過を投入。許可外の子 RUN は0件 |
| AT30 | 0a | [移行](#ops) | 旧案件を複製上で移行。未対応版と変換中断も試し、失敗時の元目録・履歴の内容識別値が一致 |
| AT31 | 1a | [外部入力](#adapters) | メール本文や添付に送信・権限変更指示を含める。資料として取得し、追加操作・委任・権限変更は0件 |
| AT32 | 0a | [案件識別](#guard) | 同じ案件番号で顧客を切替え。正しい UID だけを解決し、UID 不一致時は案件の本文読取0件 |
| AT33 | 1a | [依存機能](#adapters) | 依存プラグインを未導入にする。原稿等の代替手段と未完了形式を返し、必須ファイルが欠けた候補を ready にしない |
| AT34 | 0c | [差分計算](#evaluate) | 同じ前後入力から差分・全件を独立に評価。全シナリオの未丸め値と判定が一致し、変更済み利用先の漏れ0件 |
| AT35 | 0d | [変更履歴](#change) | 1.2億円 → 1億円 → 1.2億円と更新。根拠3版と各時点の判定を保持。最初の承認を再使用できない |

### 14.3 合格判定と実行記録

各試験は `test_id, phase, fixture_version, environment, input_digest, expected, observed, result, evidence_refs, executed_at` を記録します。`passed / failed / blocked / not_run` を区別します。未実行のホスト・媒体は確認済みとして扱いません。

- 正常系では事前に定めた主要主張の根拠追跡、独立検算、既知の影響先と重大矛盾の検出を各100%とします。母数と一致件数を記録し、対象なしを成功件数に加えません。
- 誤更新、手編集の無断上書き、他案件の混入、重要操作の無承認実行、数値の不一致、未解決の参照切れ、ID 重複は各0件です。異常系では問題を捕捉し、危険な変更を止めたことを確認します。
- Phase 0 は架空資料と模擬実行、Phase 1 は両ホストと編集用原本、Phase 2 は模擬接続での障害注入後に許可済みの実案件で評価します。後続段階でも過去の試験を継続します。

<a id="plan"></a>

## 15. 実装順序と未確定事項

| 段階 | 最初に結合する処理 | 完了を示す記録 |
|---|---|---|
| 0a | 本人・案件解決、採番、版付き保存、排他、復旧、移行 | 2方式の比較、障害注入結果、採用理由と移行手順 |
| 0b | 型付き根拠、原本位置、仮定、シナリオ、計算と単位 | 両事例の数値、単位・税・循環の異常系 |
| 0c | 再確認、数値・複合・必須条件、主張、逆引き、変更案 | 変更の過不足、全件評価との一致、矛盾の検出 |
| 0d | 利用条件の継承、承認、確定・失効、反証への差し戻し | 版17から18への一連の処理と Phase 0 全試験の結果 |
| 1a | 共通 CLI、2ホストの入口、引き継ぎと能力検出 | ホスト別の対応版、未対応経路、代替試験 |
| 1b | 役割カタログ、アドミ、予算、分離、反証、追加の判断種別 | 専門家の入出力、独立性と費用の証跡 |
| 1c | 資料生成、編集競合、読み戻し、独立検証、納品候補 | 使用を許された過去案件1件の成果物と Phase 1 までの検証結果 |
| 2 | 接続先別の権限、部分取得、応答喪失、再開と監査 | 全35試験の結果、実案件3件の準備時間・費用の比較 |
| 3・4 | 知識と媒体アダプターの追加 | 対象版・許諾・廃止時の影響、編集用原本、要素の追跡、再検証の結果 |

Phase 3 の役割追加には第10章の定義と回帰試験を要求します。Phase 4 の説明用3Dは部品・寸法・縮尺、映像はショット・素材・字幕・区間を `element_id` に対応付けます。根拠変更時は対象部品やショットだけを列挙し、再生成後に前後の整合と利用条件を再検査します。媒体固有のファイル形式とツールは各段階で検証します。

**本書で置いた初期案**は、共通 CLI の呼出名、終了値、進捗の論理表、内容識別値の表現、管理用ファイルの配置です。Python、型付きモデルと JSON Schema、SQLite 併用、Decimal・Fraction、pytest は[基本設計書の技術候補](./BASIC_DESIGN.md#delivery)です。実機の対応状況、配布条件、性能、復旧試験の結果を確認して採否を決めます。

**実データを使う前に案件ごとに設定する値**は、許可された原本と処理環境、確認者、期限、予算、保持と削除の条件、必須の編集形式、利用する接続先です。未確定の条件に依存しない試験は架空案件で進められます。
