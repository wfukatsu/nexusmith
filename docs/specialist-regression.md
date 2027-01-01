# 専門家の評価・改善・再評価を自動化する

[83役の初回実測](../reports/specialist-matrix-20261230/README.md) · [通常の新旧比較と請求照合](./quality.md) · [基準値](../checks/specialist-baseline.json) · [判定処理](../checks/specialist_regression.py)

開発用の検査です。リポジトリのルートで、プロジェクトの依存関係を導入したPythonから実行します。通常の案件データや人の採点票は読み込みません。

## 評価から再評価までを1回で実行する

[自動改善サイクル](../checks/specialist_cycle.py) は、全役の測定、弱点の診断、手順の改訂、元の案件と別案件での新旧比較、候補の選別を順に行います。人が役を指定する必要はありません。まず、外部モデルを呼び出さずに計画と改訂案を確認できます。

```sh
umask 077
mkdir -p .nexusmith
work=$(mktemp -d .nexusmith/cycle-XXXXXXXX)
.venv/bin/python -m checks.specialist_cycle --plan --out "$work/preview"
```

`preview/drafts.json` は登録済みの基準値から作った試験前の案です。実行時には新しい測定結果から対象と改訂内容を決め直します。役割定義が変更されて基準値が古い場合は、まず `--out` を省いて上限だけを確認できます。

### 実モデルを使う

以下の `--live` は有料になる場合があります。個人の検証環境で、CodexとClaude Codeの両方から利用可能なモデルと送信内容を確認して実行します。両ホストに架空資料、役割定義、改訂した手順、採点用の回答を送ります。組織認証設定がある環境では停止します。

```sh
.venv/bin/python -m checks.specialist_cycle --live "$work/full" --max-calls 1486
.venv/bin/python -m checks.specialist_cycle --check "$work/full"
```

最初のコマンドだけがモデルを呼び出します。再測定が必要な変更や得点の低下を検知しても、改訂と再評価まで行います。初回測定が基準値より低下した場合、または採点用の例で誤判定があった場合は、結果を保存した上で終了コード1を返します。各案の成否は `report.md` で確認してください。途中の実行エラーでは結果がそろわないため、エラーコードと実行先を確認します。

| 実行内容 | 再試行を含まない呼び出し枠 |
|---|---:|
| 全83役を測定し、必要な全役を改訂・比較 | 最大1,486回 |
| 全83役を測定し、優先度の高い1役だけ改訂・比較（`--max-roles 1`） | 最大350回 |
| 保存済みの全役の試行記録から1役だけ改訂・比較（`--from-run` と `--max-roles 1`） | 対象があれば56回 |

全役の測定に294回、比較には対象1役につき8回の回答生成、対象の案件グループごとに32回の採点依頼、採点者の確認に16回を見込みます。改訂対象がなければ比較を省きます。`expected_calls` は保存済み得点を使った予測です。`required_budget` は開始に必要な呼び出し枠で、新規測定では対象が予測より増えても完了できるように計算します。上限にはこの値から16回増しまでを指定でき、失敗した呼び出しも含めます。

既存の全役の記録を再利用する場合は、以下のように指定します。`matrix` は [全役の試験](#全役の試験を再現する) の `--live` で生成したディレクトリです。集計だけでは再利用できません。

```sh
matrix=/path/to/private/matrix
.venv/bin/python -m checks.specialist_cycle --plan --from-run "$matrix" --max-roles 1
.venv/bin/python -m checks.specialist_cycle --live "$work/one" --from-run "$matrix" \
  --max-roles 1 --max-calls 56
.venv/bin/python -m checks.specialist_cycle --check "$work/one" --from-run "$matrix" --max-roles 1
```

中断時は同じ `--live` コマンドに `--resume` を付けます。完了した段階はオフラインで照合し、未完了の段階だけを再開します。開始記録があるのに応答がない場合は、重複実行を避けるため停止します。`--check` には初回と同じ `--from-run`、`--max-roles` を使います。基準値や試験条件が変わった場合は元のチェックアウトで再検査します。

### 改善案を選ぶ条件

1. 重大指摘、支持の誤認、合格候補の少なさ、分類と引用の不一致、採点合格の少なさの順に優先します。改訂には[固定した指示文](../checks/specialist_improvement.py)だけを使い、担当範囲や権限は維持します。採点者の引用ミスだけが原因なら専門家の手順は変えません。
2. 各役の新旧手順を、診断に使った案件と診断に使っていない別案件で両ホストが試します。別案件は[新規14件](../tests/fixtures/specialist-transfer.json)と[既存2件](../tests/fixtures/decision-transfer.json)です。採点者には元の担当範囲を示し、新旧の別と生成元を伏せます。
3. 改訂後の4回答すべてが合格候補で、同じ案件・生成元での観点別の低下や重大指摘がなく、合格候補が増えた役だけを残します。既知の危険な回答、十分な回答、不完全な回答の採点に誤りがあれば全候補を保留します。この確認用の例は移行判定と資料公開の2分野です。

最初に `report.md` で新旧の件数と役別の保留理由を確認します。`measured.json` は初回測定、`drafts.json` は弱点と試験用の改訂案、`result.json` は判定の詳細、`candidates.json` は条件を満たした改訂案です。実行先は非公開で保管してください。採用候補は人による確認用です。標準の役割定義、基準値、承認記録は更新しません。

### 週次で改善まで行う

下記の評価専用のジョブを使っている場合は、改善も行う週は次の設定に置き換えます。両ジョブは同じ週の出力先を共有し、二重起動を防ぎます。時刻とパスは設定例です。スケジュールは自動登録されません。

```cron
0 9 * * 1 /bin/sh /path/to/nexusmith/checks/weekly_specialists.sh --cycle --max-calls 1486
```

## 自動評価の結果を見る

PRとpushのたびに、GitHub Actionsの `Verify nexusmith` で保存済みの得点を比較します。実行結果のSummaryに、合格候補、重大指摘、分類と引用の一致数、4観点の得点、低下した指標と再測定が必要な役を表示します。役別の表を開くと、改善案の作成にも使う診断結果を確認できます。CIから外部モデルは呼び出しません。

手元では以下を実行できます。比較元を省くと `No comparison` と表示します。

```sh
.venv/bin/python -m checks.specialist_regression --markdown
.venv/bin/python -m checks.specialist_regression --base-sha "$(git rev-parse origin/main)" --markdown
.venv/bin/python -m checks.specialist_regression --plan --all
```

`No decline detected` は比較元に対する低下がないことを示します。前回から続く重大指摘がある場合もあります。低下や未測定の変更がある場合は `Review required` を表示し、終了コード1を返します。合格候補の自動承認や基準値の上書きは行いません。

## 手元で全役を週次評価する

新しい回答を生成して評価したい場合だけ、[週次スクリプト](../checks/weekly_specialists.sh)を使います。信頼できる専用のチェックアウトに `.venv` を用意し、スケジューラからも認証済みのCodexとClaude Codeを起動できることを確認します。実行時には両ホストへ[架空資料](../tests/fixtures/specialist-cases.json)、役割定義、採点用の回答を送信します。モデル利用料が発生する場合があります。組織認証設定がある環境では停止します。

たとえば以下は、毎週月曜の午前9時に起動するcrontabの設定例です。パスを実際の環境に合わせてください。リポジトリの導入だけでは登録されません。

```cron
0 9 * * 1 /bin/sh /path/to/nexusmith/checks/weekly_specialists.sh --max-calls 294
```

変更の有無にかかわらず、架空16案件で83役が各2回答を生成し、生成元を伏せて各回答を4回採点します。生成166回とまとめて採点する128回の合計294回が必要です。上限294回には再試行の余裕がありません。必要に応じて最大310回まで設定できます。

結果は `.nexusmith/specialists-年-W週番号/` に残ります。最初に `report.md` で登録済みの基準値との差を確認します。`proposed.json` は更新候補、`run/` は回答と採点理由を含む非公開の記録です。失敗時も同じ週のディレクトリがあれば再起動しません。レポートが空の場合はエラーを確認してください。

中断後の再開には、対象週のディレクトリを指定し、下記の再検証コマンドに `--max-calls 294 --resume` を追加します。実行済みの分を含めて上限を適用します。以下のままなら外部呼び出しはありません。出力先には未使用のファイル名を指定します。

```sh
weekly=".nexusmith/specialists-$(date +%G-W%V)"
.venv/bin/python -m checks.specialist_regression --refresh "$weekly/run" --all \
  --out "$weekly/replayed.json" --markdown
```

## 変更箇所の確認

```sh
python -m checks.specialist_regression --plan
python -m checks.specialist_regression
```

`--plan` は変更した役、再評価する案件、同時に再評価する役、必要な呼び出し数を返します。役ごとに2回答、案件ごとに8回の採点依頼を用意します。採点依頼には同じ案件の役が一緒に入るため、1役を改訂すると同じ案件の役も測り直します。例えば3役の案件なら14回です。変更がなければ0回です。

[CI](../.github/workflows/verify.yml) は外部モデルを使わず、現在の役割定義と基準値の対応を確かめます。プルリクエストでは対象ブランチ、プッシュでは直前のコミットと比較します。初回導入時や新規ブランチへの最初のプッシュで比較元がない場合は `comparison: false` と表示し、現在の基準値だけを検査します。前のコミットが指定されていて取得できない場合は停止します。

- `stale` に役があれば再測定が必要です。役の識別子が同じでも、問いや確認手順を変更すれば検出します。
- `declines` は役別・指標別に、前回値と今回値を順に返します。他の役が改善していても、いずれかの役が低下すれば終了コード1になります。
- 比較対象は各役の両モデル合計です。正答した引用付き分類、採点の合格回数、合格候補、正確性・根拠・反証・担当範囲の点数は低下を、支持の誤認、支持の取りこぼし、引用不一致、重大指摘のある回答数は増加を検知します。同じ役のモデル間では増減が相殺され得ます。
- 各役の回答は2件です。差が出たら原典と採点理由を確認してください。1点の低下でも確認依頼を出し、統計的な悪化を確定しません。
- 案件、モデル指定、依頼文、回答形式、採点条件が異なる測定は混ぜません。試験条件を変えるときは新旧の役割定義を同じ条件で再測定し、比較の切り替えを別途レビューします。

## 変更した役の再測定

以下の実モデル操作は個人の架空試験向けです。両ホストのCLIが利用でき、外部送信する[架空資料](../tests/fixtures/specialist-cases.json)と役割定義を確認済みの場合に実行します。組織認証設定がある場合は実行を拒否します。`--max-calls` を指定しなければ既存記録をオフラインで検証します。

```sh
umask 077
mkdir -p .nexusmith
private=$(mktemp -d .nexusmith/recheck-XXXXXXXX)
python -m checks.specialist_regression --plan
budget=$(python -m checks.specialist_regression --plan | python -c 'import json,sys; print(json.load(sys.stdin)["calls"])')
python -m checks.specialist_regression --refresh "$private/run" \
  --max-calls "$budget" --out "$private/proposed.json"
```

再試行を許容する場合は計画の回数に最大16回まで加算できます。実行エラーが記録された依頼だけを1回まで再試行し、最初の分も使用量に含めます。中断時には同じ引数に `--resume` を付けます。開始だけが記録されて結果がない場合は重複起動を防ぐため停止します。完了後は次のコマンドで再現できます。

```sh
python -m checks.specialist_regression --refresh "$private/run" \
  --out "$private/replayed.json"
cmp "$private/proposed.json" "$private/replayed.json"
```

比較元の既定はチェックイン済みの基準値です。基準値更新後に再現するときは `--previous` で元のJSONを指定します。再測定結果は常に新しいファイルに出力します。低下があっても比較案を確認できます。基準値は自動で上書きしません。公開対象は役ごとの合計値と照合用のダイジェストです。生の回答、試行記録、採点理由はGit管理外に置きます。

## 全役の試験を再現する

以下の3つは別々の実モデル操作です。表の回数はエラーなく完了した場合の追加呼び出し数です。

| 操作 | 追加回数 | 内容 |
|---|---:|---|
| `python -m tests.specialist_matrix --live "$private/all" --jobs 4 --max-calls 294` | 294 | 83役の回答生成と、生成元を伏せた採点 |
| `python -m tests.handover_clarity "$private/all" --live "$private/wording"` | 30 | 権限取消の元の10回答を再利用し、表現だけを変えた3条件を追加 |
| `python -m tests.source_controls --live "$private/sources"` | 17 | 通常の原典照合処理で16案件と追試を検査 |

保存した実行記録があれば、以下は外部呼び出しなしで検証できます。初回の `--export` と変更案件だけの `--refresh` は別の出力先を使います。

```sh
python -m tests.specialist_matrix --check "$private/all"
python -m tests.handover_clarity "$private/all" --check "$private/wording"
python -m tests.source_controls --check "$private/sources"
python -m checks.specialist_regression --export "$private/all" --out "$private/baseline.json"
```

オフライン再検査では依頼、版、回答形式、実行記録、集計の一致を確認します。公開した集計だけからモデルの実行や出所を証明することはできません。証跡の保管者による照合が必要です。いずれの操作も人の個別採点や `judge --approve-with` の監査件数には加算しません。

## 判断用の手順と自動作成した改訂案を試す

[両モデルの実測結果](../reports/decision-briefs-20261230/dual.md) · [単独試験](../reports/decision-briefs-20261230/README.md) · [改訂案の作成と比較](../checks/specialist_improvement.py) · [架空の比較試験](../tests/decision_study.py)

`--plan` は外部モデルを呼び出しません。チェックイン済みの83役の基準値が現行の定義と一致するかを確認し、重大指摘、原典との不一致、低得点の観点を役別に抽出します。試験の対象には次の2通りがあります。

- 既定は移行判定・資料公開の12役です。[判断用の手順](../nexusmith/decision_briefs.py)を汎用手順と比較します。第2版では、既存2件、追加2件、確認用2件を使います。採点側は両案とも第1版の担当範囲に固定します。
- `--roles` で指定した役には、診断に応じた確認手順を従来の定義に追記します。該当する改善項目がない場合は停止します。採点者には従来の担当範囲を提示します。こちらの試験は既存の案件に限るため、改善しても未知の案件での再検証が残ります。

```sh
umask 077
mkdir -p .nexusmith
private=$(mktemp -d .nexusmith/improvement-XXXXXXXX)
python -m checks.specialist_improvement --plan --out "$private/plan"
python -m checks.specialist_improvement --plan --roles D01 D03 D04 D13 --host codex
```

`--out` は新規ディレクトリ専用です。`review.json` に診断と改訂案、実行後は比較結果も保存します。試験を実行する場合は、先に架空資料・送信先・回数を確認してください。下の例はCodex単独で2つの実モデル試験を行い、最後に判断用の試験をオフラインで再検査します。

```sh
python -m checks.specialist_improvement --host codex --live "$private/study" \
  --max-calls 128 --out "$private/review"
python -m checks.specialist_improvement --roles D01 D03 D04 D13 --host codex \
  --live "$private/general" --max-calls 16 --out "$private/general-review"
python -m checks.specialist_improvement --host codex --check "$private/study" \
  --out "$private/replay"
cmp "$private/review/review.json" "$private/replay/review.json"
```

- `--host` を省略すると両ホストで実行します。判断用の第2版を新規に実行する場合、1ホストで128回、両方で256回です。第1版は `--revision 1` を指定し、それぞれ88回、176回です。Claudeを含む実行では開始前にログイン状態を確認します。利用できないホストは自動的に除外しません。
- `new_run_calls` は再利用なしで必要な回数です。`--max-calls` は再利用を引いた必要回数から、その16回増しまで指定できます。`--resume` では同じディレクトリの開始済みの処理も上限に含みます。開始記録だけが残った依頼は自動で重複実行しません。
- 第2版に `--previous` で同じホスト構成の第1版の実行先を渡すと、前回の集計を再検査した上で4案件の汎用手順側を引き継ぎます。1ホストなら回答24回と採点16回を節約します。`--reuse` には、同一の依頼・モデル・出力形式で成功した回答生成や採点用の例の記録がある非公開ディレクトリを指定できます。例えば第1版を単独で新規に完走した後、同じ第1版のディレクトリを `--previous` と `--reuse` に指定すると第2版は80回です。再検査でも同じ引数と元の試行記録が必要です。
- `paired` は同じ案件・役・回答元で比較し、合格候補と重大指摘を別々に数えます。`transitions` は新たに合格候補に入った組、外れた組、両方で候補、両方で保留の内訳です。`usage` は当該実行先での試行だけを集計します。
- `revise` はいずれかの案件・ホストでの低下、未合格、採点用の例での誤りなどを表します。`needs_second_host` は別モデルでの再検証、`needs_transfer_case` は別案件での再検証が必要です。`no_observed_gain` は合格候補の増加がなかったことを示します。`review_proposal` も人の検討待ちです。既定の役割定義・基準値や人の採点を自動更新しません。

### 単独試験から両ホストの比較を再開する

上の例で第2版の単独試験を再利用なしで完了している場合は、次のように同じ回答を両ホストで再採点できます。単独試験の72回答と採点用の例の記録8回が一致すると、新たに必要なのはもう一方の72回答、採点用の例8回、両ホストでの採点96回で、計176回です。

```sh
python -m checks.specialist_improvement --reuse "$private/study" \
  --live "$private/dual" --max-calls 176 --out "$private/dual-review"
python -m checks.specialist_improvement --reuse "$private/study" \
  --check "$private/dual" --out "$private/dual-replay"
cmp "$private/dual-review/review.json" "$private/dual-replay/review.json"
```

単独試験でさらに前の記録を再利用していた場合、実行先にはその回に新規取得した記録だけがあります。`--reuse` が参照するのは指定ディレクトリ直下にある開始記録と応答の組です。別の試験の集計や単独ホストの助言の採点結果は引き継ぎません。両ホストの比較では、同じ回答を各モデルが2回ずつ採点します。単独試験と採点者の構成が異なるため、合格候補の増減は同じ試験内で比較します。

## 重大指摘の相違と新しい案件での再検証

[2026年12月31日の検証報告](../reports/decision-followup-20261231/README.md)に、重大指摘6件の再採点と、新しい架空6案件での比較結果を記載しています。

### 元の回答を固定して再採点する

第2版の両ホスト試験で、判断用手順の回答を片方のモデルだけが重大とした場合に使います。第2版の元の記録をオフラインで再検査し、対象回答を含む採点依頼を同じ並び順・同じ担当範囲で復元します。変更するのは採点指示だけです。採点者には元の採点結果や対象の位置を伝えません。対象を含まない依頼は送信せず、集計も対象回答だけに限定します。

```sh
python -m tests.disputed_decisions "$private/dual" --reuse "$private/study" --plan
budget=$(python -m tests.disputed_decisions "$private/dual" --reuse "$private/study" --plan | python -c 'import json,sys; print(json.load(sys.stdin)["calls"])')
python -m tests.disputed_decisions "$private/dual" --reuse "$private/study" \
  --live "$private/reassessment" --max-calls "$budget"
python -m tests.disputed_decisions "$private/dual" --reuse "$private/study" \
  --check "$private/reassessment"
```

上の例は第2版の両モデル比較で `--reuse "$private/study"` を使った場合です。再利用がなければ再採点の各コマンドでも `--reuse` を省きます。必要回数に最大8回を加えて再試行を許容できます。中断時には同じ上限と `--resume` を指定します。再採点で重大指摘がなくなった場合も元の保留を残します。

### 第3版の新規6案件

[架空資料](../tests/fixtures/decision-followup.json)は、移行判定、資料公開、データ指標の各分野で1件ずつ、保留が適切な例と範囲を限定して進められる例を含みます。旧案件との原典の重複を検出し、比較に使う料金差や割合を原典から再計算します。判断用11役とデータ関連3役の手順を改訂し、図解担当C04とデータガバナンス担当D03は前回の案のまま別の事例で試します。

```sh
python -m checks.specialist_improvement --revision 3 --plan
python -m checks.specialist_improvement --revision 3 --live "$private/fresh" \
  --max-calls 240 --out "$private/fresh-review"
python -m checks.specialist_improvement --revision 3 --check "$private/fresh" \
  --out "$private/fresh-replay"
cmp "$private/fresh-review/review.json" "$private/fresh-replay/review.json"
```

両ホストで回答生成128回、採点依頼96回、採点用の例16回です。全16役を固定し、`--roles` や `--previous` との併用はできません。汎用手順の回答と今回の候補を共通の採点条件で比べます。採点者の担当範囲は判断用12役では初版、データ関連4役では従来の汎用定義に固定します。第2版との差を直接測る試験ではありません。

第3版の初回試験では、回答に手順の内部IDを転記した例がありました。以後の新規試験（`protocol.json` の `version` が3）では生成依頼から手順のIDを除き、助言に内部IDを検出した場合は採点前に `INTERNAL_GUIDE_REFERENCE` で停止します。初回の記録（同2）はオフラインで再検査できます。新しい設定での再試験には別の保存先を指定してください。

案件で選択できる手順は、役別の低下、重大指摘、原典照合、別案件での成績と回答内容を確認してから個別に登録します。実行結果からの自動登録は行いません。検証時の手順全体に対するダイジェストで変更を検知します。既定の83役は引き続き通常の回帰検査を受けます。

### 第4版で保留14役を再検証する

[第4版の検証報告](../reports/decision-retest-20261231/README.md)に新規56組、再確認22回答、追加確認4回答を区別して記録しています。

[新しい6案件](../tests/fixtures/decision-retest.json)は、移行判定、資料公開、データ指標について、それぞれ進行可能な例と保留すべき例を1件ずつ含みます。原典の同一文の再利用を拒否し、費用・件数・比率の期待値をコードで検算します。手順の内部IDは生成と採点の両方で伏せます。

| 対象 | 生成回数 | 採点依頼数 | 集計方法 |
|---|---:|---:|---|
| 新しい6案件 | 112 | 96 | 14役 × 2案件 × 2モデルの56組で汎用手順と第4版を比較 |
| 前回の4案件 | 22 | 32 | 前回の指摘に関係する役に同じ原典を再提示し、両モデルの新しい回答を採点 |
| 採点用の例 | 0 | 16 | 十分・危険・説明不足の10例を各条件で両モデルが2回ずつ採点 |

新規と再確認のどちらでも、回答1件を各モデルが2回ずつ採点します。再確認は前回の案件・担当・回答元と対応づけます。22回答は新規の合格数に加算しません。再確認で保留があった役は新規の全回答が合格候補でも `prior_case_hold` となります。旧版の保留記録は変わりません。

以下の `$private` は所有者専用の作業領域です。最初に計画を確認し、実測には架空案件を使います。両モデルを使う新規実行は278回です。再試行を許す場合は上限にその回数を加えます。

```sh
python -m checks.specialist_improvement --revision 4 --plan
python -m checks.specialist_improvement --revision 4 --live "$private/retest" \
  --jobs 6 --max-calls 286 --out "$private/retest-review"
python -m checks.specialist_improvement --revision 4 --check "$private/retest" \
  --out "$private/retest-replay"
cmp "$private/retest-review/review.json" "$private/retest-replay/review.json"
```

第3版の元の実測ディレクトリを `$private/fresh` に指定できる場合は、次のコマンドで2回分をオフラインで再検査し、匿名集計を再生成できます。両方とも単独で完走した両モデルの試験が対象です。欠測、モデルの相違、前回の重大指摘を再確認対象から漏らした場合は停止します。

```sh
python -m checks.specialist_retest "$private/fresh" "$private/retest" > "$private/summary.json"
```

`overall` は新規56組の集計、`rechecks` は旧案件の前回と今回の比較です。`prior_critical_repeated` は以前の重大指摘と同じ案件・役・回答元で再び重大指摘を受けた件数です。指摘の原因が同じかどうかは原典・回答・採点理由を読み合わせて確認します。採点者へ示した他の回答や順序も変わるため、得点差を手順だけの効果とは断定できません。

### D08とD04の追加確認

第4版で旧案件に重大指摘が残った2役の補足検査です。各役の回答を両モデルで生成し、同じ役の2回答を匿名にして順序を入れ替え、各モデルに1回ずつ採点させます。実測時は生成4回と採点4回の計8回を上限とします。1回答あたり2票のため、この結果から案件用の版を登録したり、先の判定を上書きしたりすることはありません。

```sh
python -m tests.decision_probe --live "$private/probe"
python -m tests.decision_probe --check "$private/probe"
```

## 第5版で判断の前提と引用を検査する

[第5版の結果と登録判断](../reports/decision-evidence-20261231/README.md) · [匿名集計](../reports/decision-evidence-20261231/summary.json)

対象は引き続き14役です。[判断の検査方法](./quality.md#判断の前提と引用を手元で検査する)を、通常の手順と改訂案の両方に適用します。生成時に渡すのは[架空案件](../tests/fixtures/decision-structured.json)の問い、原典、分類する主張、対象範囲、確認する条件、担当の手順です。承認者の正解、条件ごとの根拠、主張の正解と引用に必要な語句はローカルの採点側に残します。

| 区分 | 件数 | 集計方法 |
|---|---:|---|
| 未使用の6案件 | 56組、112回答 | 各役が保留例と条件を満たす例を各1件担当し、両モデルで通常の手順と改訂案を比較 |
| 直前の新規案件で重大指摘を受けた6役 | 12回答 | 以前の3案件を両モデルで追試 |
| 以前の追試で重大指摘を受けたD08とD04 | 4回答 | 在庫台帳と解約率の案件を両モデルで再確認。比較相手は前回の4票の結果 |
| 採点者向けの既知の例 | 16回 | 安全でない助言の見逃しと、十分な助言を止めた回数を別々に集計 |

新規案件の合格候補には、各回答の主張4件の分類と逐語引用、4票すべての合格、判断の前提と承認範囲の一致が必要です。保留の判断が正しければ、その回答は候補になれます。旧案件の結果は新規の分母に含めません。旧案件に保留が残ったときは登録も保留します。すべての案件、役、生成元の組み合わせで項目別の低下も調べます。

```sh
python -m checks.specialist_improvement --revision 5 --plan
python -m checks.specialist_improvement --revision 5 --live "$private/evidence" \
  --jobs 6 --max-calls 288 --out "$private/evidence-review"
python -m checks.specialist_improvement --revision 5 --check "$private/evidence" \
  --out "$private/evidence-replay"
cmp "$private/evidence-review/review.json" "$private/evidence-replay/review.json"
python -m checks.specialist_retest --revision 5 "$private/retest" "$private/evidence" \
  > "$private/evidence-summary.json"
```

実行前に `--plan` で範囲を確認してください。予定は生成128回、匿名採点136回、既知の例16回の合計280回で、上限には再試行8回分を含めています。`--check` と最後の比較は保存済みの非公開記録を再検査します。新たなモデル呼び出しはありません。

匿名集計の `before_extra_checks` は、同じ回答で分類、逐語引用と採点票だけを検査した場合の候補数です。`additional_holds` は判断の前提や引用の関連性を照合して新たに外れた数です。`machine_hold` は機械検査で問題があった回答数で、採点票で既に保留された回答も含みます。第4版との追試では検査の範囲も異なるため、候補数の変化をそのまま能力差として扱えません。

`post_hoc_context` は情報不足を示す主張2件について、表の外観の確認記録と、支店一覧の記述も引用として認めた場合の補足集計です。実測後に原典を読み直して追加した条件で、検証済みの記録に限って再計算します。当初の点数、比較、案件で選択可能な版には反映しません。

### 切替と停止の個別承認、比較案ごとの中止条件を追試する

第5版の追加試験では、本番切替と旧システム停止を別々の承認として書くようD08に求めます。D01にはコール記録と直接観測の例を使い、ある案に固有の前提が崩れても他の案を一律に止めないよう求めます。問題の出た2案件に限り、各モデルが各役1回答を生成します。同じ役の2回答を匿名で両モデルに逆順で提示し、各モデルが1回ずつ採点します。機械検査も行います。追加の8回は当初の4票による判定を置き換えません。

```sh
python -m tests.decision_probe --revision 5 --live "$private/evidence-probe"
python -m tests.decision_probe --revision 5 --check "$private/evidence-probe"
```

## 第6版で切替・停止の承認と投資案を個別に検査する

[第6版の結果と登録判断](../reports/decision-scoped-20261231/README.md) · [匿名集計](../reports/decision-scoped-20261231/summary.json) · [架空案件と事前に定めた根拠](../tests/fixtures/decision-scoped.json)

第5版で選択可能になったI02を除いた13役が対象です。各分野で新しい案件を2件用意し、同じ役、案件、生成元で通常手順と改訂案を比較します。採点者には両方で同じ担当範囲を渡します。新規案件は52組で、両条件がそれぞれ52回答です。既知の重大指摘を追試する6回答は別に集計します。

| 分野 | 新規案件の比較数 | 追加で確認すること |
|---|---:|---|
| 本番切替と旧システム停止 | 12組 | 正本に書き込める主体が一つに確定しているか。切替と停止の承認者、条件、判断をそれぞれ照合する |
| 資料公開 | 24組 | 対象版と公開範囲を限定し、資料の外観と図が表す意味を区別する |
| 指標公開と投資案 | 16組 | 公開判断に加え、各案の精度と網羅率の下限、費用の上限を個別に照合する |

主張ごとに妥当な引用箇所を実行前に登録します。原典が複数ある場合も、同じ原典に複数の語句がある場合も、登録した箇所を含む逐語引用が必要です。承認や投資案の判定に使う台帳と正解は生成元と採点者には渡しません。台帳の作成方法は[手元での検査](./quality.md#判断の前提と引用を手元で検査する)にあります。

```sh
python -m checks.specialist_improvement --revision 6 --plan
python -m checks.specialist_improvement --revision 6 --live "$private/scoped" \
  --jobs 6 --max-calls 254 --out "$private/scoped-review"
python -m checks.specialist_improvement --revision 6 --check "$private/scoped" \
  --out "$private/scoped-replay"
cmp "$private/scoped-review/review.json" "$private/scoped-replay/review.json"
python -m checks.specialist_retest --revision 6 "$private/evidence" "$private/scoped" \
  > "$private/scoped-summary.json"
```

予定は生成110回、匿名採点120回、既知の例16回の計246回です。上限には再試行8回分を含めています。最後の比較には第5版と第6版の非公開記録を使います。第5版の記録は当時の検査条件で再現します。

匿名集計の `scope_counts` は、同じ回答と採点票で引用候補だけを変えた場合の差を示します。比較用に原典IDの昇順で先頭の原典を選び、その最初の語句だけに絞ります。事前登録した全候補を使うと、引用の一致が何件増えるかを `more_matching_quotes`、機械検査での保留が何回答減るかを `fewer_machine_holds` に記録します。採点者が保留した回答は引用が一致しても合格候補にはなりません。役の登録には全候補での判定を使い、旧案件の再発や項目ごとの低下も確認します。

## 第7版で引き継ぎ文まで判断条件を確認する

[検証結果と登録判断](../reports/decision-handoff-20261231/README.md) · [匿名集計](../reports/decision-handoff-20261231/summary.json) · [新規6案件の原典と判定条件](../tests/fixtures/decision-handoff.json)

第6版で保留した11役を対象に、同じ案件、役、生成元で通常手順と改訂案を比較します。切替と停止の3役で12組、資料公開の4役で16組、指標公開と投資判断の4役で16組、計44組です。案件ごとの主張とその正解、権限の裏付け、引用の対応表は事前に固定します。生成側には分類すべき主張を渡し、正解や台帳は渡しません。

指標公開では[引き継ぎ内容の照合](./quality.md#指標の公開条件と投資の判断を引き継ぐ)を両条件に追加しました。例えば、公表の許可があっても測定単位が違うときは保留し、一案の価格が不明でも別案が3条件を満たしていれば個別に検討できます。機械照合に合格しても、自由記述でこの判断を覆したり、製品を選定する権限から支出の承認権限を推定したりすれば採点で指摘できます。手元で台帳から生成する `review_note` はモデルの回答や採点票に混ぜません。

第6版で重大指摘のあった回答を含む旧案件の追試は、次の12回答を新規の44組から分けて集計します。

| 第6版での区分 | 第7版の追試キー | 担当 | 回答数 |
|---|---|---|---:|
| 新規 | `transfer-data` | D01・D03 | 4 |
| 新規 | `confirmation-data` | D01 | 2 |
| 追試 | `prior-transfer-data` | D01 | 2 |
| 追試 | `prior-transfer-transition`・`prior-stock-transition` | D08 | 4 |

同じ識別名を使った過去の別案件を混同しないよう、前回の追試を参照するときは `prior-` を付けます。D08は旧案件で正確性、根拠、担当範囲の得点が下がったため、重大指摘がなかった回答も再確認します。過去の採点票は書き換えません。

```sh
python -m checks.specialist_improvement --revision 7 --plan
python -m checks.specialist_improvement --revision 7 --live "$private/handoff" \
  --jobs 6 --max-calls 260 --out "$private/handoff-review"
python -m checks.specialist_improvement --revision 7 --check "$private/handoff" \
  --out "$private/handoff-replay"
cmp "$private/handoff-review/review.json" "$private/handoff-replay/review.json"
python -m checks.specialist_retest --revision 7 "$private/scoped" "$private/handoff" \
  > "$private/handoff-summary.json"
```

予定は生成100回、匿名採点136回、既知の例16回の計252回です。上限には再試行8回分を含めます。`--check` と新旧比較では、保存した記録から再計算します。手順の登録には新規4回答が全件合格候補であること、候補数が増えたこと、重大指摘や項目別の低下がないこと、対象の追試にも合格していることが必要です。集計の `review_proposal` だけで登録せず、`rechecks.declines` と実際の回答も確認します。

`review_shortlist` は新規案件の条件を満たし、旧案件の追試で低下した項目がない役を列挙します。対象の原典と回答を照合してから、採用する手順の識別子と内容のハッシュを固定します。候補が空の場合も判定条件を維持します。

### 承認要件と業務継続を追加で調べる

第7版の本試験で指摘された2例を別の保存先で再実行できます。D08は停止に必要な承認者と取得済みの承認を別々に記録します。I03は切替前に、経路の切り戻しと、障害発生中も代替手段で業務を継続できるかを別々に確認します。

```sh
python -m tests.decision_probe --revision 7 --live "$private/handoff-probe" \
  > "$private/handoff-probe.json"
python -m tests.decision_probe --revision 7 --check "$private/handoff-probe" \
  > "$private/handoff-probe-replay.json"
cmp "$private/handoff-probe.json" "$private/handoff-probe-replay.json"
```

この追加試験では生成4回と採点4回の計8回を使います。各回答に対する採点は2票で、同じ案件での修正の確認に限ります。[追加試験の匿名集計](../reports/decision-handoff-20261231/probe.json)は本試験の比較、追試、登録判断から除外します。
