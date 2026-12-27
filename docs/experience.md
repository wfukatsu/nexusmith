# 操作できる試作品（経営ダッシュボードと業務フロー）

案件の台帳から作る経営ダッシュボード（`dashboard`）と、UI/UX の調査所見から作る業務フローの試作品（`ux-trial`）の使い方です。どちらも 1 つの HTML をブラウザで開くだけで動き、通信を行いません。出力は平文なので、案件と同じく所有者だけが読める場所に置いてください。

## 経営ダッシュボード

顧客向け表示では台帳の公開範囲に加えて、関連付けた受領資料の開示制限を確認します。権限のない入力に付随する注記も表示対象外です。公開条件が確認できない場合は原本の権限を担当者に確認してください。

```sh
work=$(mktemp -d)
nexusmith finance nexusmith/examples/cash-flows.json --out "$work/briefs"
nexusmith run "$work/briefs/scenario-1.json" --customer demo --project invest --mode Auto --out "$work/case"
nexusmith dashboard "$work/case" --out "$work/screen" --scenarios nexusmith/examples/dashboard-scenarios.json
nexusmith dashboard "$work/case" --check "$work/screen" --scenarios nexusmith/examples/dashboard-scenarios.json
```

`--out` には存在しないディレクトリを指定します。ディレクトリは 0700、ファイルは 0600 で作り、途中で失敗した場合は何も残しません。出力は次の 3 つです。

| ファイル | 内容 |
|---|---|
| `index.html` | ダッシュボード本体。データは `<script type="application/json" id="data">` に入っており、テキストエディタで読めます |
| `evidence.json` | 画面の要素と台帳の参照（`AS-002@1` など）の対応表 |
| `manifest.json` | 上の 2 ファイルの SHA-256 |

### シナリオ

基本シナリオは台帳の値そのものです。悪化と改善は `--scenarios` の JSON で与えます。対象は入力行（`F-`、`AS-`）だけで、値と根拠を書きます。値に `null` を書くと欠測として扱います。

```json
{
  "downside": {
    "note": "Fictional lower demand in both years",
    "inputs": {"AS-008": {"value": "55", "basis": "Fictional demand floor, year 1"}}
  }
}
```

3 つのシナリオはすべて台帳と同じ計算（`compute`）で評価します。`--scenarios` を省くと、悪化と改善は「未指定」と表示され、台帳と同じ値から始まります。ツールが悪化や改善の数値を作ることはありません。

画面上部の比較表は、回収期間、TCO、ROI、NPV、案件の主要指標、判定基準、採否を並べ、単位と根拠の版（`CALC-022@1`）を示します。指標の見出しは台帳の行名から決めます。該当する行がない指標は「Not modelled」と表示し、0 とは書きません。年末キャッシュフローの案件には回収期間の行がないため、累積純額（`Y1 cumulative net` など）が初めて 0 以上になる年を読み取って表示します。

### 画面での試行

「Try assumptions」で出発点のシナリオを選び、入力値を書き換えると結果表が更新されます。

- 入力は 15 桁以内の 10 進数です。台帳と同じ規則なので、画面で通る値は変更案にも使えます。規則に合わない入力は「Error:」と理由を表示し、欠測として扱います。
- 空欄は欠測です。その値に依存する結果は「Unverified」になり、採否は「Undetermined」になります。
- 0 で割る計算は「Undefined: division by zero」と表示し、下流の結果にも原因を示します。
- 判定基準の左右が等しいときは「exactly at the threshold」と表示します。
- 各入力には 3 つのシナリオの最小値と最大値を示し、範囲外の値には「outside the scenario range」と表示します。
- 画面の先頭と通知欄に、試行が概算であり保存されないことを表示します。

計算は台帳と同じ順序の有理数演算で行い、判定は厳密な値で決めます。表示桁は台帳と表計算（`estimate.xlsx`）に合わせ、倍精度に丸めてから小数第 2 位を偶数丸めします。

合否は「✓ Pass」「✗ Fail」「? Undetermined」、差分は「▲ +17.19 JPY higher」「▼ −34.71 JPY lower」「= No change」と文字で示します。色で意味を区別する箇所はありません。表には見出し（caption）と行・列の見出しセル（`th scope`）があり、入力欄にはラベルと説明が結び付いています。

### 試行を案件に反映する

画面は案件を書き換えません。反映するときは理由を入力して「Prepare change request」を押し、表示された JSON を保存して通常の変更承認に渡します。

変更依頼を用意した後に数値や理由を直したり、シナリオを切り替えたり、リセットしたりすると、画面上の依頼内容とダウンロードリンクは消えます。新しい条件で依頼を作り直してください。保存済みのファイルは変更されません。

```sh
nexusmith dashboard "$work/case" --propose dashboard-request.json   # change.preview を作る
nexusmith confirm "$work/case" CHG-001                              # 本人が端末で確認
nexusmith apply "$work/case" CHG-001
nexusmith build "$work/case"
nexusmith dashboard "$work/case" --out "$work/screen-2"             # 新しい版の画面
```

`--propose` は変更案を作るだけで、承認の記録や適用は行いません。変更依頼には案件 UID、版、画面を出力した時点の台帳の指紋（`stamp`）が入っています。案件の版が進んだ後に古い画面の依頼を渡すと `STALE_REVISION` で拒否します。別の案件の依頼は `SCOPE_DENIED` です。古い画面かどうかは `--check` でも確かめられます（`STALE_DASHBOARD`）。

### 閲覧者と根拠

`--audience customer` を指定すると、公開範囲が `customer` の行だけを埋め込みます。社内向けの行は、名称、値、出典、参照 ID のいずれも HTML と `evidence.json` に入りません。社内向けの行に依存する結果も同様です。行を伏せた場合、採否は「Withheld for this audience」と表示し、伏せた行数だけを示します。案件全体が社内向けのときは表題と問いも伏せます。指定を省くと案件の閲覧者設定に従います。

### 対応表（evidence.json）

```json
{"id": "indicator-npv", "file": "index.html", "selector": "#indicator-npv", "role": "output",
 "refs": ["CALC-022@1"], "inputs": ["AS-001@1", "AS-002@1"]}
```

`elements` は画面の要素ごとに、直接の参照（`refs`）と、さかのぼった入力（`inputs`）を持ちます。現行の制作物がある場合は表計算のセル（`estimate.xlsx#Cost!C5`）も入ります。`refs` は参照から要素への逆引きです。`revision` と `stamp` で、どの版の台帳から作ったかを確かめられます。

## 業務フローの試作品

```sh
nexusmith ux-trial nexusmith/examples/ux-trial.json --out "$work/prototype"
```

入力は 1 つの JSON です。架空の業務だけを扱い、`subject.fictional` が `true` でない入力は拒否します（`FICTIONAL_SUBJECT_REQUIRED`）。実在の顧客の資料は案件ディレクトリで扱ってください。

| 項目 | 内容 |
|---|---|
| `subject` | 業務の ID、名称、組織名、`fictional` |
| `research` | 利用者テストの実施状況（`user_testing`）と、所見の出どころ（`sessions`） |
| `users`、`metrics` | 利用者と評価指標 |
| `findings` | 所見。`kind` は `observation`（観察事実）か `hypothesis`（仮説） |
| `flow` | 役割、画面、入力項目、完了画面 |
| `checks` | 確認項目。所見、画面、指標に結び付ける |

### 観察事実と仮説

すべての所見に、利用者、目的、現行のつまずき、改善案、評価指標を書きます。どれかが欠けた所見、画面か確認項目に結び付いていない所見は受け付けません。

- 観察事実には出どころ（`session`）が必要です。
- 仮説には検証方法（`test`）が必要です。仮説に `quote` や `session` を書くと `HYPOTHESIS_QUOTED`、`HYPOTHESIS_AS_OBSERVATION` で拒否します。
- 発言の引用は、聞き取り、利用者テスト、アンケート、問い合わせ記録に基づく観察事実だけに書けます。
- `user_testing` が `not_conducted` のとき、利用者テストを出どころにした所見は書けません。

画面の「Why this screen looks this way」には、観察事実は「Observed fact (S-01, support log, 2026-11-02)」、仮説は「Hypothesis, not validated with users」と表示します。

### 出力

| ファイル | 内容 |
|---|---|
| `index.html` | 試作品。画面定義を埋め込んでいます |
| `screens.json` | 編集できる画面定義 |
| `checks.json` | 所見の対応表（`trace`）、4 つの経路、アクセシビリティの確認項目、確認項目の一覧 |
| `evidence.json` | 画面、入力項目、確認項目と所見の版（`UX-001@1`）の対応表 |
| `impact.json` | `--previous` を指定したときだけ。訂正の影響範囲 |
| `manifest.json` | 各ファイルの SHA-256 |

`screens.json` をテキストエディタで直し、試作品の「Load screens.json」で読み込むと、その定義で動かせます。読み込みはブラウザ内で行い、ファイルを送信しません。ラベルのない項目、未定義の役割、終わりに到達しない画面遷移は読み込み時に拒否し、元の定義を保ちます。

元の架空業務と組織が一致し、調査所見と利用者テストの実施状況を維持した定義だけを読み込めます。調査結果を直す場合は元の調査資料を更新して再生成します。定義の読込後は前のセッション記録を表示しません。取消の確認中に役割を変更すると、「Keep working」や Esc で戻る時点で変更後の役割を確認します。

### 4 つの経路

作成時に、画面定義から次の経路があることを確かめます。足りなければ `PATH_MISSING` で止まります。

| 経路 | 試作品での動き |
|---|---|
| 通常完了 | すべての画面を操作できる役割で最後まで進む |
| 入力エラー | 必須、桁数、整数と範囲、選択肢の検査で止まり、先頭の誤りにフォーカスが移る |
| 権限不足 | 役割に許可のない画面で、誰が操作できるかを示し、戻る・取消・役割の切替を選べる |
| 取消・再開 | 取消の確認の後、入力を下書きとして残し、再開か破棄を選べる |

役割は画面上部で切り替える模擬のもので、認証は行いません。入力した値はページを閉じると消えます。外部サービスへの書き込みや保存は行いません。

### キーボードと支援技術

- Tab で移動し、Enter で次へ進みます。Esc は取消の確認を開き、確認中の Esc は作業に戻ります。
- 画面が変わると見出しに、入力エラーのときは先頭の誤った項目にフォーカスが移ります。
- 入力項目にはラベルがあり、必須か任意かを文字で示します。
- エラーは画面上部の一覧（`role="alert"`）と項目の直下に文章で示し、項目と `aria-describedby` で結び付けます。

### 記録

試作品は、完了、迷い（「I am not sure what to do」と入力エラー）、手戻り（戻る、再開、やり直し）、権限不足、取消の回数を数えます。「Show session record」で JSON を表示し、保存できます。記録に入力値は入りません。

試作品は利用者テストを経ていません。画面の先頭、`checks.json`、記録のすべてに `prototype_user_testing: not_conducted` と明記し、記録は予行（`participant: rehearsal`）として扱います。過去に利用者調査を行っていても、新しく作った試作品は未検証です。確認項目は `status: not_run` で出力します。

### 所見が訂正されたとき

所見の内容を直したら `version` を上げ、前回の出力を `--previous` に渡します。

```sh
nexusmith ux-trial corrected.json --out "$work/prototype-2" --previous "$work/prototype"
```

結果と `impact.json` に、変わった所見（`UX-001@1` から `UX-001@2`）、見直す画面、入力項目、確認項目、変更のない画面が出ます。該当する確認項目は `checks.json` で `recheck: true` になります。内容を変えたのに版を上げていない場合は `VERSION_REQUIRED` で止まります。

前回の出力と今回の入力で業務の ID、名称、組織名のいずれかが違う場合は `SUBJECT_MISMATCH` で拒否します。入力の各要素に `subject` を書いた場合は、業務の ID と一致しないと `FOREIGN_MATERIAL` で拒否します。存在しない所見や画面への参照も受け付けません。

## 検証

```sh
python -m unittest tests.test_dashboard tests.test_ux_trial -v
```

- 既知の例（初期投資 100、割引率 10%、2 年間の便益 75・費用 10）で、NPV 1550/121、TCO 120、ROI 1/4 を独立に計算し、画面のデータ、`estimate.xlsx` のセルの値・数式・表示桁、判定条件と照合します。
- 画面の計算と表示は、Node.js で HTML 内のスクリプトを実行し、台帳の計算結果と行ごとに照合します。丸めの境目になる値も含みます。Node.js がない環境では、この 4 件を省略します。
- 表の見出し、ラベル、文字による合否と差分、外部 URL や通信の呼び出しがないことを検査します。
- 試作品の 4 つの経路、フォーカスの移動先、ラベル、エラーの結び付け、記録の集計を検査します。

## 制限

- 画面での試行は、見積の順位付け（最安優先の比較）を再評価しません。該当する案件では注意書きを表示します。順位は変更案の作成時に確かめてください。
- 行を伏せた画面では、全体の採否を計算しません。
- 回収期間の読み取りは年末単位です。年の途中の回収時点は求めません。
- 読み上げソフトでの実機確認は行っていません。`checks.json` の `manual` は `not_run` です。
- 試作品の入力検査は、必須、桁数、整数と範囲、選択肢に限ります。正規表現による検査は扱いません。
- 試作品の下書きはページを開いている間だけ保持します。
