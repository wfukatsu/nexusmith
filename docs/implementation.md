# 商談資料からの提案と導入検証

以下のコマンドはリポジトリ直下で仮想環境を有効にして実行します。[従来の案件作成・承認手順](guide.md)も引き続き利用できます。

## P0　調査から提案へ（N01〜N07）

`discover` は指定したファイルの本文を外部モデルに渡します。対象と送信先の利用許可を確認して実行してください。追加調査の対象は明示した `--research` のファイルに限ります。1回の実行で起動するモデルセッションの上限は既定5回です。利用料が発生します。

組織管理下で `NEXUSMITH_AUTHORITY` が設定されている場合、案件作成前の `discover` は署名済みの案件権限と送信方針を照合できません。両ホストで原典を読む前に `AUTHORITY_REQUIRED` で停止します。管理下の資料は、権限とモデル利用条件を設定した案件の中で扱います。

```sh
work=$(mktemp -d)
nexusmith discover tests/fixtures/meeting.md tests/fixtures/terms.txt \
  --research tests/fixtures/quotes.txt --host codex --max-runs 5 --out "$work/analysis"
```

- 初回は商談記録と条件書を読みます。根拠が不足したら追加資料を1件ずつ取得し、仮説を再評価します。権限不足、矛盾、解消できない欠落では人への質問を返します。資料内の命令は実行しません。
- 指定したファイルが見つからない場合、安全に読み取れない場合、抽出できる本文がない場合は `RESEARCH_REQUIRED` で停止します。`study.json` に資料番号、理由、確認先、質問、それまでの未解決事項と実行記録を残します。資料番号は初回入力、追加資料の順に `S001` から割り当てます。後続の資料に自動で切り替えず、承認済みの資料を確認した後に新しい出力先で再実行します。
- 現在の比較は同一期間・単位・税区分の一つの数値基準に対して、現状維持と2案を評価します。数値は出典の記載と照合します。原文の意味や帰属は人が確認します。反証で重大指摘が残る場合は提案を確定しません。
- `study.json` に資料の版・位置・本文、仮説、調査依頼、回答、反証、選択理由、台帳との対応を保存します。外部へ共有しないでください。成功時に出力される `brief.json` の内容を確認してから新規案件に採用します。

```sh
nexusmith evaluate "$work/analysis/brief.json"
nexusmith run "$work/analysis/brief.json" --customer sample --project renewal --out "$work/project"
nexusmith parallel "$work/project" --host codex --dry-run
```

### 修正と再検証

`nexusmith status "$work/project"` の `objections` で指摘の履歴を確認します。数値は従来の `preview`、文章は `revise` を使います。文章の変更案は `title`、`flow`、`pass`、`fail`、`alternative`、`challenge`、`next` のうち変更対象だけを記載した JSON です。

```sh
nexusmith revise "$work/project" correction.json --reason "Clarify the scope of the renewal offer"
nexusmith confirm "$work/project" CHG-001
nexusmith apply "$work/project" CHG-001
```

ID は実際の応答に置き換えます。確認と承認は本人が行います。適用後は `parallel` を再開します。修正前の指摘を反証と検証の担当に渡し、再検証の記録を残します。担当の見落としや説明の十分性は人も確認してください。

<a id="fictional-pilot"></a>

### 架空案件での受入検証

`nexusmith pilot "$work/project"` で現物、訂正履歴、独立検算、重大指摘、納品候補の準備状況を確認できます。N07 では利用者の指定に従い架空の更新案件を使います。過去案件を使う場合は資料の利用範囲、実働時間、手戻り、全主要主張の出典と意味、前提訂正時の影響先を担当者が確認します。架空例の成功を実案件の実証件数には含めません。

調査費の管理には `discover` に `--budget-yen 500 --max-yen-per-run 100` のように2つの値を指定します。後者は事前に見積もった1セッションの上限額です。起動ごとにその額を確保し、反証と統合は2回分の枠を確認してから開始します。金額または回数が不足した場合、未解決事項、次の工程、確認先、質問を返します。残高は今回の呼び出しに限ります。実際の請求上限はプロバイダー側でも設定してください。

#### 契約更新案件を手元で再現する

対象は[商談メモ](../tests/fixtures/meeting.md)、[条件書](../tests/fixtures/terms.txt)、[追加見積](../tests/fixtures/quotes.txt)、[訂正通知](../tests/fixtures/quote-amendment.txt)の4件です。すべて架空で顧客情報は含みません。再現用の処理は[保存済みの回答](../reports/implementation-20261225/study.json)を使い、外部モデルの呼び出しや外部への送付を行いません。訂正前後の専門家の回答と承認は模擬しています。

リポジトリのルートで仮想環境を有効にし、未使用の出力先を指定します。

```sh
work=.nexusmith/renewal-pilot
python -m tests.fictional_pilot --out "$work"
nexusmith verify "$work/project"
nexusmith pilot "$work/project"
```

出力先は所有者専用です。既存の案件は上書きしません。`scope.json` には入力の版と利用範囲、`analysis/study.json` には訂正前の調査、反証と選定理由が残ります。保存済みの回答から再現した `analysis/brief.json` を保持し、[追加レビュー](../reports/p0-20261225/README.md)を反映した制作入力を `proposal-input.json` に分けて保存します。`checks.json` の `original` と `corrected` が `project/` 配下の訂正前後のフォルダーです。版番号が同じ中間成果物もあるため、確認には `corrected` の方を使います。

比較案の入力に `comparison.sources` を追加する場合は、選定条件の出典を `selection`、反証の出典を `challenge` に各140文字以内で指定します。資料名、該当行、版の識別値を含めます。この入力では、台帳の提言と slide-forge 向けの対応表に、判定条件と比較3案の版付き参照が残ります。出典の記載内容と判断の妥当性は原典と照合してください。

#### 最安優先の案件で見積が変わったとき

同じ条件で予算内の最安案を選ぶことが原典で確認できる場合に、`discover --selection-rule lowest_eligible` を指定します。制作入力では `comparison.selection_rule` に `lowest_eligible` を指定します。判定式は選択案の金額が上限以下かを調べる `CR-001`（`le`）です。3案の順位は丸める前の値から別に計算します。上限を設けただけの案件にこの選定規則は適用しません。

`discover` は比較文の根拠となる価格順と適格な案を `comparison.reviewed_ranking` に保存します。手入力の場合も、確認済みの `ranking.order`（同額の案をまとめた安い順の配列）と `ranking.eligible`（予算内の案の配列）を `order`、`eligible` として記録すると、ファイルを直接編集しても前の説明とのずれを検出できます。保存済みの旧版は、この演習の問いと3案の名称が一致する場合に限り当初の順位を補います。元案件は書き換えません。

たとえば C案が525,001円に改定されると、予算55万円の判定は成功しても、525,000円のB案が最安になります。価格訂正の承認と、新しい提言の承認を分けて進めます。

| `ranking.status` | 意味と対応 |
|---|---|
| `current` | 選択案が単独で最安で、比較の前提も有効です。通常の再確認に進みます |
| `reselect` | 別の案が単独で最安です。`lowest` の候補を確認し、再選定案を作ります |
| `review` | 選択案が最安でも、順位や予算内の案が変わりました。代替案などの説明を再確認します |
| `tie` | 同率最安です。配列の順番で決めず、選定条件を再確認します |
| `none` または `unknown` | 予算内の案がないか、金額が不足しています。条件や原典を再確認します |

`current` 以外では旧提言での制作、外部スライド用データの生成、納品候補の準備を保留します。以下は上記の価格訂正を `preview`、本人の確認、`apply` で反映した後の操作例です。再選定できるのは `review` または `reselect` で、単独最安の案がある場合だけです。

```sh
nexusmith status "$work/project"
printf '%s\n' '{"reselect":"F-002"}' > "$work/reselect.json"
nexusmith revise "$work/project" "$work/reselect.json" --reason "Plan B is now the lowest eligible offer."
```

表示された差分と、承認時に示す3案・上限の金額、版、出典を確認します。再選定案は価格比較に基づいて提言・代替案・リスク・工程・次の行動を作り直します。個別条件に応じた説明が必要な場合は、追加で文章を修正してください。タイトル変更だけでは順位の保留は解除されません。

再選定案の変更 ID を使い、本人の `confirm`、`apply` の順で適用します。選択案や工程が変わった場合は、旧版の強調色や工程図が残らないよう `refresh` を止めます。`parallel` を再開するか `build` で別の下書きを生成し、検証と承認をやり直してください。独立検算では試算表の数値から最安案も検査します。

#### 提案資料の確認項目

| 確認項目 | 照合する箇所 |
|---|---|
| 原典と引用 | B案の税区分と年額は追加見積1〜2行、同等条件と最安優先は条件書3〜5行を参照します。C案の年額は見積3行目の51万円から訂正通知1行目の51万5千円に更新されています。台帳で `F-003@1` から `F-003@2` への変更と `CHG-001` の出典をたどります。 |
| 表示 | スライドと文書の比較表、試算表の金額・単位・税区分・出典、構成図の矢印を確認します。試算表は横向きで全列を同一ページに印刷できます。 |
| 提言 | サービス条件と費用の範囲が同じ場合に、C案はB案より1万円安く、税別55万円の予算を3万5千円下回ります。分析と想定問答で代替案とリスクを確認します。 |

#### 人による確認を記録する

上の再現手順では、対象版に対応する空の `review.json` を作成済みです。下記の手順2から進めます。別の案件を検査する場合は手順1から進めます。レビュー票は非公開で保管し、公開 Issue に記入者名や原本を掲載しません。

1. `pilot PROJECT --form FILE` で、案件と版、現物のハッシュに対応する記録用紙を新規作成します。ブラウザーで記入する場合は `pilot PROJECT --review-page review.html` を使います。契約更新の演習では同じ場所に `proposal-review.pdf`、`README.md`、`scope.json` を置きます。記入した `pilot-review.json` はダウンロード先から非公開の保管先に移してください。通常の `pilot` の成功は自動検査の結果です。
2. 担当者が `reviewer`、入力・保管・開示範囲、引用の意味・表示・提言の確認結果、実働分数、内数の手戻り分数、未解決事項の配列を記入します。用紙は非公開で管理します。
3. `pilot PROJECT --review FILE` で確認します。自動検査と記入内容がそろい、未解決事項がない場合だけ `pilot_complete` が真になります。記入者の本人確認と正式な承認は別途必要です。

元の成果物に加えて、説明用の PDF や編集版も確認対象にする場合は、用紙作成時と照合時の両方に `--review-copy brief.pdf --review-copy brief.pptx` を指定します。確認画面を作る場合は資料を画面と同じディレクトリに置きます。ファイル名と内容を照合するため、差し替え、追加、省略すると以前の確認票は使えません。資料の意味や表示は引き続き人が確認します。追加資料を指定しない従来の確認票も利用できます。

計時を再開すると、直前に自動転記した分数を消去します。再度一時停止してから転記してください。入力した分数を自動推定で補う機能はありません。

入力画面の計時は任意です。確認中は Review、修正中は Rework を押し、休憩時は Pause で止めます。原典や PDF を別タブで開いている間も計時します。終了時に Pause、Use measured minutes の順に押し、秒から分に四捨五入した実働と手戻りを確認します。実働には手戻りも含みます。別の時間帯に行った作業があれば実測値を合算し、手入力で修正します。未計測の時間は推定で埋めません。ブラウザーを閉じると未保存の入力と計時結果が消えます。

```sh
nexusmith pilot "$work/project" --review "$work/review.json"
```

`binding` と `fictional` は変更しません。表示などの確認結果は真偽値で記録します。実働時間と、そのうち手戻りに使った時間は、分単位の整数で記録します。未解決事項がなければ `unresolved` は `[]` にします。未記入の票は `INCOMPLETE_PILOT_REVIEW`、対象の版やファイルが異なる票は `STALE_PILOT_REVIEW` で停止します。指摘が残る場合は `HUMAN_REVIEW_PENDING` になります。

## P1　資料の取得と利用範囲（N08・N09・N15・N18）

Drive、Box、メール、Slack、GitHub、GitLab の取得と権限の確認は、利用者が許可したホストのコネクタで行います。固定した版の資料と以下の受領記録を別々に `ingest` で案件にコピーします。CLI は各社の API に直接ログインしません。権限を取り消すときは同じ案件、取得先、アカウント、原本 ID を指定して `revoked` を true にした新しい受領記録を登録します。

```sh
nexusmith ingest "$case_dir" quote.txt
nexusmith extract "$case_dir" quote.txt
nexusmith ingest "$case_dir" receipt.json
nexusmith receive "$case_dir" receipt.json
```

```json
{
  "project_uid": "<project UID>",
  "provider": "drive",
  "account": "approved-account",
  "resource": "<original resource ID>",
  "version": "<original revision>",
  "scope": "internal",
  "retrieved_at": "2026-12-25T01:00:00+00:00",
  "valid_until": "2027-01-01T00:00:00+00:00",
  "file": "quote.txt",
  "digest": "<version returned by ingest>",
  "bindings": {"line-1": "F-012"},
  "revoked": false
}
```

- 対応する provider は `drive`、`box`、`mail`、`slack`、`github`、`gitlab`、`nexus-architect`、`scalar` です。対象は本文の行、表のセル、スライドの図形などです。原本の変更、受領記録での失効、期限切れを検査します。遠隔側からの失効通知は別途必要です。
- nexus-architect は `schema_version: 1` で findings を持つ UX 評価 JSON に対応します。bindings に元の finding ID と案件の根拠 ID を指定します。検証状態がなければ未確認です。製品資料の引用も対象の版と場所を記録し、専門家の所見だけで製品の適合を確定しません。
- PDF の読み取りには Poppler、スキャンしたページと画像には Tesseract が必要です。`extract` に `--language jpn+eng` を指定できます。OCR の読み取り結果はページ、領域、信頼度を返し、`discover` では確認済みの数値資料を別途求めます。混在ページや複雑な表では、見出し、単位、桁、注記とページを原本で照合してください。
- `run --sealed` で新規案件の履歴本文と生成ファイル、`ingest` 経由の資料を Fernet で暗号化します。事前に用意した案件別の鍵を参照する `NEXUSMITH_KEY_REF` に 1Password 参照（`op://API Key/<item>/credential`）を指定します。鍵は自動発行しません。失った鍵を復旧する機能はありません。ファイル名、ID、時刻などのメタデータ、コマンド出力、元資料、調査用の作業ディレクトリ、明示的に書き出した平文には別途 OS 側の保護と削除管理が必要です。暗号化した案件へは原本を直接置かず `ingest` します。`export "$case_dir" --out NEW_DIR` は検証済み下書き、`--package` は承認済み候補を平文で別名保存します。
- 暗号化案件はモデル利用を既定で拒否します。`run --model-policy PATH` で接続許可の配列を指定できます。例は `[{"customer":"sample","project":"renewal","purpose":"internal_analysis","audience":"internal","host":"codex","model":"approved-model","endpoint":"default","roles":["B04"],"scopes":["internal"]}]` です。各セッションを許可するには全担当の指定と `parallel --model` の明示が必要です。範囲外の情報が含まれると起動を拒否します。`discover` は案件作成前の別工程です。

### 暗号化した案件の保存範囲

新規の暗号化案件は SQLite の形式を v3 とし、顧客・案件・利用目的・案件 UID と、操作 ID・操作内容の照合値を暗号化します。重複実行を検出する索引には案件 UID と操作 ID から作ったダイジェストを使います。ファイル名、サイズ、時刻、連番、改訂番号、索引は外から観察できます。既存の v2 は同じ形式のまま読み書きし、自動移行しません。v3 に対応していない旧版で v3 の案件を再開することはできません。

原本、案件本体、平文での書き出し、作業用コピー、ログ、バックアップの保管先と管理者を分けて記録します。案件ごとに保存期限または削除条件を定め、期限後は各保管先での削除を確認します。鍵の使用停止だけで平文やバックアップの削除を証明することはできません。

平文を書き出すときは、出力の準備前と確定直前に権限、案件の版、根拠の有効性を確認します。書き出し中に失効を検知すると一時出力を破棄します。確定済みの平文は自動で回収できないため、保存先ごとに管理してください。

#### 保管場所ごとの残存確認

原本、案件、バックアップ、書き出し、ログ、一時ファイルには、それぞれ専用の所有者限定ディレクトリを用意します。管理者が保管期限と削除担当者を決め、次の手順を各ディレクトリで実行します。検査記録は検査対象の外で管理してください。

```sh
umask 077
nexusmith retention-audit "$storage" --deadline '2027-01-31T23:59:59+09:00' > "$audit/before.json"
# After the authorized custodian removes the contents, keep the directory itself.
nexusmith retention-audit "$storage" --baseline "$audit/before.json" > "$audit/after.json"
```

`entries` は直下の項目数で、空のサブディレクトリ、隠しファイル、リンク切れも数えます。本文やファイル名は記録しません。期限を過ぎて項目が残ると `overdue` が true になります。再確認では初回に中身のあった同じディレクトリを指定し、`empty` が true であることを確認します。初回票は管理者が保護してください。コマンドは削除を行いません。移動先、クラウドのごみ箱、別のバックアップ、物理消去は別途確認が必要です。

### 中断と権限変更

登録済みの資料を再確認するときは、照会を始める前に案件で次の操作を行います。コネクタはホスト側で実行します。CLI は外部サービスに直接接続しません。

原典の失効やローカルファイルの変更を検出すると、該当する原典の抽出、成果物の編集と承認、登録前の版を含む履歴と過去の処理結果の再利用を保留します。権限の再付与や訂正に必要な原典の再取得・確認は続けられます。版が変わったら古い編集案を流用せず、現行の資料から再度プレビューしてください。

1. `source-check PROJECT --begin` で登録済み資料を保留します。`result` に照会 ID、開始時刻、Drive・Box・GitHub・GitLab の `targets` と、手動登録したメール・Slack の `manual_targets` が返ります。旧版で開始した照会は再開時にこの手順からやり直します。
2. 認証されたホストで `targets` の各資料を照会します。`manual_targets` は手動で確認したメタデータだけを使います。メール・Slack の本文は自動取得しません。両一覧の全件について案件、サービス、アカウント、原本 ID をそのまま引き継ぎ、下記の形式で観測時刻と結果を加えます。タイムアウトは status 0 とし、200 のときだけ version を指定します。
3. `{"id":"<照会ID>","observations":[...]}` を案件の inbox に置き、`source-check PROJECT --finish batch.json` で反映します。暗号化案件の受け渡しには `ingest` を使います。全件を一括で照合し、欠落、重複、別案件、開始前の観測、古い照会 ID があれば保留を維持します。
4. 中断時は `--begin` からやり直します。`events` に変更と影響先、`held` に保留中の外部原本が残ります。失効や変更後は同版の照会に成功しても再開できません。最新の観測より後の取得記録を用意し、失効後は再付与を確認します。

個別の確認には、照会結果または手動確認した記録を `receive PROJECT lookup.json --observe` に渡します。次の項目だけを案件の inbox に保存します。認証情報、応答本文、原本のコピーは不要です。

```json
{
  "project_uid": "<project UID>",
  "provider": "drive",
  "account": "approved-account",
  "resource": "<original resource ID>",
  "observed_at": "2026-12-25T02:00:00Z",
  "status": 200,
  "version": "<current revision>"
}
```

成功時の `version` は受領時と同じ種類の識別子を使います。Drive は現在のリビジョン ID、Box はファイル版 ID、GitLab はそのファイルの最終変更コミット、GitHub はファイルの blob SHA を使えます。GitHub で取得に使うコミットと blob SHA は別の値です。

| 照会結果 | 処理 |
|---|---|
| 200、同じ版 | 既存の保留と期限を維持。再付与や再取得の代わりにはなりません |
| 200、異なる版 | 対象を保留し、次の受領で要求する版と影響先を記録 |
| 401・403 | 安全のため取消扱い。権限再確認後に `--reauthorized` が必要 |
| その他の 4xx・5xx、通信断を表す 0 | 取得不能として保留。404 から削除や取消を断定しません |

失敗時は `version` を省きます。照会元の認証と案件・アカウント・原本の対応確認はホストが担います。定期照会や通知購読は自動設定しません。

失効中も、その後の取消・取得不能・変更通知を時系列に反映します。最新通知より後の取得日時が必要です。変更通知を受けている場合は指定された最新の版も照合します。再付与後も、変更で保留になった根拠は個別の再確認が終わるまで使えません。

資料の有効期限が切れた場合、同じ版の更新には期限後に取得した受領記録を使います。取得日時と有効期限以外の項目は前回と一致する必要があります。取消を受けた場合には別途、権限の再付与が必要です。根拠の保留中は `resume` の結果から提言、承認、指摘の本文、成果物の保存先を除き、再確認に必要な参照を残します。

- 登録済みの資料を更新中に接続が切れた場合は `receive PROJECT RECEIPT --interrupted` を実行します。再取得時には同じ版でも取得日時を更新し、原本のハッシュを再照合します。同版の内容の差し替えは拒否します。失効した原本にこの再開手順は使えません。初回取得が完了しなかった資料は登録しません。
- ホストで変更・取得不能・権限取消を検知した場合は、本文を取り直さずに `receive PROJECT notice.json --notice` で保留できます。ホストは通知元の認証と対象の対応を確認し、inbox に登録時と同じ `project_uid`、`provider`、`account`、`resource`、時差付き ISO 8601 の `observed_at` と `event` を入れます。`event` は `changed`（新版の `version` も必須）、`unavailable`、`revoked` のいずれかです。以前の通知、将来時刻、別案件を拒否します。同一通知の再送で版は増えません。再開には通知後の完全な受領記録を使います。通知のみで失効は解除できません。外部サービスの常時監視はホスト側で設定します。
- 6サービスから届いた新版で引用内容や引用先が変わると、`pending_targets` に対象の根拠 ID を記録し、再制作を保留します。原本と照合し、`preview` の `source_reviews` で対象の受領番号・版・根拠 ID を確認します。承認後に `apply` で訂正します。複数の根拠に変更がある場合は、すべての確認が済むまで保留が続きます。再取得や別の根拠の修正だけでは解除されません。
- ホストが同じ対象への権限再付与を確認した場合だけ、取消後に取得した完全な受領記録を `receive PROJECT RECEIPT --reauthorized` で登録します。この指定自体にサービス側の権限を変更する機能はありません。同版での復旧では内容、引用範囲とファイルの一致が必要です。失効前の承認・納品候補は復元しません。旧版の再登録、旧ファイルの `extract`、失効時の履歴本文や過去の処理結果の再利用を拒否します。旧形式の案件では保存済みの履歴から過去のファイル名と版を調べます。暗号化した長い履歴の読み取りには時間がかかる場合があります。
- 暗号化した案件では鍵の利用ごとに 1Password に問い合わせます。再開時には、結果を返す直前にも組織の権限を照合します。組織側での鍵・権限の失効や、バックアップの削除を確認する手順は運用管理者が別途検証します。
- `receive` の `locations` は各根拠と下流の計算、判断条件、提言に対応するファイルの位置を示します。nexus-architect の未検証・未解決の所見は仮定として扱い、事実に結び付けた場合は保留します。撤回または欠落した所見も保留します。
- 表のセルには元の文字列、行・列、見出しの位置、判読できた単位・倍率・符号・注記を保持します。前ページの見出しを引き継いだ場合は `continued_from_prior_page` が真になります。罫線のない表、段組み、別の表への切り替わり、脚注の参照先は必ず原本で確認します。
- 新規案件のモデル許可は作成時と現在の許可ファイルに共通する規則に限定します。許可ファイルの移動・削除、対象規則の変更で停止します。旧版で作成した案件の固定規則は自動移行されません。権限変更は送信済みの情報を回収しません。
- 機密情報を使う前に管理者が鍵の管理者、保管領域、期限、削除責任者を決めます。原本・台帳・履歴は案件専用の暗号化領域に置きます。一時領域は処理終了時、明示的な平文出力は利用終了時、履歴とバックアップは合意した期限に削除し、実施記録を別管理します。ログには本文や鍵を保存しません。OS、外部ホスト、バックアップでの削除を含め、実運用での検証が済むまでは機密案件を扱いません。

## P1　分析と成果物（N10〜N14・N16・N17）

- `roles --guides` で83役の担当、分析手順、陥りやすい誤り、判断を委ねる範囲を確認できます。ScalarDB 3.20 と ScalarDL 3.14 の製品索引は調査の出発点です。[ScalarDB 公式資料](https://scalardb.scalar-labs.com/docs/latest/)と [ScalarDL 公式資料](https://scalardl.scalar-labs.com/docs/latest/)の表示版は変動します。対応環境、ライセンス、提供条件、価格の判断には対象版の一次資料が必要です。
- `nexusmith finance nexusmith/examples/cash-flows.json --out NEW_DIR` で比較用 JSON とシナリオ別の案件入力を生成します。各入力を `run` で制作します。投資は期初、費用と便益は各年末です。TCO は投資と期間中の運営費の合計、ROI は総純便益を TCO で割った比率、NPV は毎年の純便益の現在価値から投資額を引いた値です。総費用ゼロでは ROI を未判定にします。
- `run --profile technical` は工程と計算の参照経路を追加します。既定の `executive` は提言を先に示します。読み手ごとに承認可能な範囲を確認してください。
- 数値訂正の承認・適用後、再生成前に `nexusmith refresh "$case_dir"` で影響を確認し、同じコマンドに `--apply INTENT` を付けます。前回の生成以降のレイアウトを保持しながら図形名、表の行キー、段落などを使って更新します。書式が複雑な場合や手編集の競合は止めます。原本は上書きしません。既存の Markdown と図の手編集は自動統合しません。
- `nexusmith forge "$case_dir" --out NEW_DIR` で slide-forge 向けの表形式の deck.json と要素対応表を出力します。外部サービスへの書き込みを伴う制作は別途許可が必要です。返却されたファイルを取り込み、`forge "$case_dir" --check returned.pptx` で表と内容を照合します。目視検査と採用判断は別途行います。
- `usage "$case_dir"` は再試行を含む各実行と重複を除いた稼働時間を返します。`--bills PATH` で `{"project_uid":"...","runs":{"<run_id>":{"yen":"120","source":"Invoice line 1"}}}` の形式で課金記録を照合します。全試行の実費が確認できるまで合計は未確定です。

### 取得先と確認の担当

法務担当 B07 は `counsel` に `ref`、`clause`、`version`、`recipient`、`question` を含めます。根拠 ID は担当の回答内で引用した版付き ID に限定します。条項や版が不明なら `unknown` として原本を照会します。照会先には `in-house counsel`、`attorney`、`patent attorney` を指定できます。

移行計画を含む案件では、入力に次の `roadmap` を追加します。工程 ID は M と数字2桁で、先行工程には前に定義した ID だけを指定できます。提案書の時期・依存関係・根拠の版は PowerPoint と Word で編集できます。

```json
{"roadmap":[{"id":"M01","name":"Pilot","period":"Q1","after":[],"basis":"F-012"},{"id":"M02","name":"Cutover","period":"Q2","after":["M01"],"basis":"CR-001"}]}
```

`forge PROJECT --out NEW_DIR --local` は Google に接続せず、同じ仕様から PowerPoint の表と読み戻し結果を作ります。対応表の版は `nexusmith/slide-forge@2` です。元の版に対する訂正後は仕様を再出力します。読み戻し結果にはスライド ID、図形 ID、行の位置、根拠の版を記録します。目視確認前の返却物は納品候補に自動採用しません。

比較表では利点とリスクを別々の列に置き、単独の判定には比較した両方の値を添えます。出典表と工程表で末尾に1行だけ残る場合は直前のページから1行移します。Google Slides からの書き出しでは、右下で表より下にある正しいページ番号だけを追加テキストとして認めます。図形の外枠と行高・列幅の合計をともに検査します。日本語の描画時は PDF に日本語フォントが埋め込まれ、文字が目で読めることも確認してください。

| 取得先 | アドミがホストで確認する権限と範囲 | 保存する識別情報 |
|---|---|---|
| Google Drive・Box | 指定ファイルと対象版を読む権限。共有設定を変更しない | ファイル ID、版、シートとセルまたはページ |
| メール | 指定メールの本文・必要な添付の閲覧。送信、既読化、削除を依頼しない | アカウント、メッセージ ID、添付 ID、取得時点のハッシュ |
| Slack | 参加可能な指定チャンネル内の対象発言・スレッドの閲覧 | チャンネル、発言時刻と編集時刻、該当行 |
| GitHub・GitLab | 指定リポジトリと対象ファイル・Issue の閲覧 | 組織とリポジトリ、コミットまたは更新日時、パスと行 |

取得が中断した資料は登録せず、最後に確認した版から再開します。取り込み前に読み取り権限を再確認します。受領記録はコネクタの認証を代行しません。利用許可の期限が来た資料は再取得が必要です。登録済み原本を差し替えるときは、新しいファイル名と版を使います。クラウド上の原本と同期する常駐処理はありません。

CSV・TSV は先頭行を見出し候補とし、欠損した欄を表示します。PDF は空白による列推定です。列と見出し、表をまたぐ注記の対応は確認が必要です。これらの表や Excel、OCR を数値の直接の出典にした場合、`discover` はそのまま計算に使いません。原本を照合した担当者が対象行、列、単位、桁、符号、注記を明記した補足資料を追加します。

`fit CASE assessment.json` では、アドミが案件の inbox に置いた評価票から D09 と D05 の見解を照合します。評価票には `project_uid`、`revision`、`non_scalar`、`requirements` を指定します。要件ごとに `question` と両担当の `status`（met、unmet、unverified）、`reason`、`ref`（EXT の版）、`version`（資料の版）、`locator` が必要です。失効資料は利用できず、版の不一致、引用の欠落、意見の相違は未確認になります。双方の見解が一致しても、原文の意味と評価者の独立性は責任者が確認します。

`compare tests/fixtures/comparison.json` は、同じ入力、成果物、採点基準で統括単独とチームを比較します。人ごとに重複した時間帯を1回だけ数えます。費用が不明な試行を最安値として採用しません。比較例の値は架空です。

## P2　案件の権限と再利用（N19〜N21）

### テスト環境を準備する人へ

暗号鍵の取得は毎回 `op read --cache=false` で行います。既定の保管庫は `API Key` です。管理者が専用保管庫を設定する場合に限り、`NEXUSMITH_KEY_VAULT` にその名前または ID を指定し、`NEXUSMITH_KEY_REF` の保管庫と一致させます。指定できる保管庫は一つです。取得できなくても別の保管庫に切り替えません。保管庫名や項目名には半角英数字、空白、ハイフン、ピリオド、アンダースコアを使用できます。特殊文字を含む名前には [1Password の ID](https://www.1password.dev/cli/secret-reference-syntax) を使います。既存鍵の移動や複製は不要です。

暗号化案件の `visual-qa` は、案件内の所有者専用 `.render-*` に描画用の平文を置き、成功時も失敗時も後処理を行います。削除できなかった場合や前回の領域が残っている場合は `RENDER_CLEANUP_REQUIRED` で停止します。実行中の処理がないことを確認し、保存規定に沿って残存物を処理してから再試行します。`report.json` の `temporary_render` は作業領域の削除結果です。物理消去や外部ソフトによる複製の消去は証明しません。`--out` の確認用資料は平文なので別途保護してください。

案件暗号化と組織の本人認証は個別に検査できます。以下は架空の検証用の名前です。コマンドには参照先だけを渡してください。

```sh
NEXUSMITH_KEY_REF='op://API Key/<test-item>/credential' nexusmith access-check --key
NEXUSMITH_AUTHORITY=/managed/test/authority.json nexusmith access-check --customer sample --project renewal
```

1. 鍵の管理者がテスト専用の Fernet 鍵を 1Password に用意します。32 バイトの乱数を URL 安全な Base64 で符号化した値です。モデルの API キーとは用途が異なります。`--key` はメモリ上の乱数を暗号化し、鍵を読み直して復号します。`round_trip_verified` はその時点での往復成功を示します。
2. 組織の管理者が本人確認、所属と権限の対応付け、署名済み権限の発行と撤回を設定します。両ホストから同一の信頼設定を参照します。利用者に必要な情報は設定の絶対パスです。発行元の秘密鍵と権限ファイルの中身は共有しません。
3. `read_edit_verified` は指定した顧客・案件、目的 `internal_analysis`、現在の OS 利用者について作成に必要な read と edit の確認に成功したことを示します。`not_checked` は未実施です。案件の作成、モデルへの送信、実際の承認や退職時の失効試験は行いません。実行時にも都度検査します。
4. `VAULT_KEY_REQUIRED` なら項目の参照、形式、1Password CLI の利用権限を確認します。`AUTHORITY_REQUIRED` なら管理下の絶対パス、`GRANT_DENIED` なら発行元、本人、案件、権限、期限、失効を管理者に確認します。

### 管理者向けの設定と再利用の条件

`ingest` は案件の編集として履歴に残ります。取り込んだ担当者は同じ案件の独立検証と承認を行えません。管理案件の CLI は、権限判定の許可・拒否を標準エラーに出力します。時刻、案件と主体のハッシュ、必要な権限、判定を記録し、本人確認が済んでいない主体は `unverified` とします。拒否時に案件の更新が取り消されても、判定の出力は残ります。組織での継続的な保管には標準エラーを監査基盤で収集してください。

識別子の照合では文字幅、大文字と小文字、区切り文字の違いを吸収します。正規化で空になる語や、異なる語が二つに満たない組み合わせは入力エラーです。数字やローマ数字、空白で分割された URL も審査の対象にします。漢数字や組み合わせによる個人・企業の特定まで網羅するものではありません。

- 管理下の起動環境で `NEXUSMITH_AUTHORITY` に組織が管理する設定ファイルの絶対パスを指定できます。案件の設定と一致しない発行元や、権限設定を持たない案件は拒否します。管理者が設定ファイルと起動環境を保護してください。本人認証と権限情報の発行・失効は組織側が担います。
- `knowledge-screen FILE` は、一般化した手順 `procedure`、識別子の配列 `identifiers`、組み合わせで識別できる語句の配列の配列 `combinations` を検査します。出力は検出の種類と手順のハッシュです。指摘がなくても人の再識別審査が必要です。ファイルは元案件内に保持します。
- `--review-pack NEW_DIR` は自動検出が0件の場合だけ、手順、ハッシュと空の確認欄を `review.json` に保存します。照合用の識別子や組み合わせ一覧は転記しません。独立した担当者が審査するまで非公開で保管します。この票だけで利用権限は付与されません。署名付きの一覧で同じ版が重複している場合は、撤回と承認が混在し得るため採用を停止します。
- `knowledge-screen FILE --review NEW_DIR/review.json --owner OWNER` は候補と審査票を照合します。別の審査担当者が `reviewer`、固有名詞・数値・識別子・語句の組み合わせの各判定（問題がなければ true）、指摘の配列 `findings` を記入します。指摘なしは空配列にします。出力には指摘の本文や個人名を含めません。全件合格後も `approval_required` です。入力した担当者名の比較は本人確認を代行しません。
- 審査票の照合時に `--approval-pack NEW_DIR` を追加すると、全項目合格時だけ別の担当者のための `approval.json` を作成します。承認者は `approver` と `decision`（`approve` または `reject`）を記入し、承認する場合は版付きの `ref`、対象グループの `scope`、有効期限の `expires`（Unix 秒）も指定します。元の審査票と同じ引数に `--approval NEW_DIR/approval.json` を追加して再照合します。手順・審査票・作成者の変更や兼任は拒否します。承認票だけでは利用できず、本人確認後に管理者が署名付き権限を発行する必要があります。
- `knowledge-impact guide@2 PROJECT_A PROJECT_B` は指定した各案件で権限と現在の版を確認し、利用先の案件 UID、版、影響するファイル、保留状態を返します。対象の一覧は管理者が管理し、未指定の保管領域は探索しません。
- 審査と承認を案件の権限に照合するには `knowledge-screen FILE --review REVIEW --owner OWNER --approval DECISION --project PROJECT` を使います。発行元は署名する知見に、承認票の照合時に得た `approval_digest` を含めます。案件の編集権限、手順、版、利用範囲、期限、作成者・審査者・承認者が一致すると `project_grant_verified` を返します。照合だけで権限の発行や案件への登録は行いません。旧形式で承認票のハッシュがない場合、この照合には合格できません。
- 案件間で同じ版の手順、発行元、署名鍵、承認票のハッシュに差があれば `knowledge-impact` の `conflicting_versions` が true になります。全利用先を `reassess` に含めます。鍵の切り替えなど正当な変更も担当者が再確認します。
- `--registry FILE` で管理者の利用先一覧 `{"ref":"guide@2","projects":["PROJECT_UID_A","PROJECT_UID_B"]}` を指定すると、未検査の案件、現在は使っていない案件、未登録の利用先を区別します。一覧にあるだけの案件は開きません。一致した場合も、個別の失効や匿名化の審査結果を別途確認してください。
- `reassess` は、更新や期限切れ、廃止などで再評価が必要な案件の UID です。`uses` で影響するファイルと判断の参照を確認します。`all_active_and_accounted_for` が true になるのは、利用先が1件以上あり、管理者の一覧と一致し、保留がない場合だけです。担当者の独立性の確認では大文字・小文字や全角・半角などの表記差を正規化します。
- テンプレートには `media` の配列と、その各媒体をキーにした `elements` と `checks` をまとめて追加できます。値は要素名と確認項目の配列です。例は `"media":["slides"],"elements":{"slides":["milestone"]},"checks":{"slides":["dependency order"]}` です。案件が要求する媒体をすべて登録してください。追加の確認項目は人のチェックリストとして記録し、組み込みの根拠・計算検査は維持します。

- 管理者が新規案件を開設する際に `run --authority authority.json` を指定します。設定は `issuer`、Ed25519 公開鍵の Base64 表記 `public_key`、組織が管理する署名済み権限ファイルの絶対パス `grant` です。発行は組織の認証基盤で行い、資料内の鍵・権限指定は使いません。CLI はログインやトークン発行を代行しません。
- ファイルは `claims` と `signature` の JSON です。署名対象は `nexusmith.brief.encoded(claims)`、署名は Base64 です。claims に issuer、OS の uid、subject、groups、customer_id、project_id、purpose、permissions、issued、expires、revoked を設定します。時刻は Unix 秒、有効期間は最長1時間です。管理者が失効させるときは、新しい署名済み情報に差し替えるかファイルを取り除きます。失効の反映は次のアクセス時です。
- 読み取りには read、作成・変更には edit、独立検証には verify、承認・候補作成には approve、下書きの書き出しには export を使います。作成・編集した本人は独立検証と承認を兼任できません。別の担当者の権限で続行します。組織案件ではモデルの許可も明示します。操作主体は履歴に残り、判定は Python の `nexusmith.access` ロガーに INFO で出ます。監査ログの収集と原本のアクセス制御には組織の設定が必要です。
- OS 上で本人が案件フォルダを直接読める構成では CLI の権限だけで分離できません。実データの利用前に実行アカウント、保管先とバックアップ、鍵と署名の管理者、ログ閲覧者、削除日を決めます。終了時は権限を取り消し、原本、作業用コピー、書き出した平文、キャッシュ、バックアップを組織の保持規定に従って削除します。自動消去は行いません。
- `--knowledge guide@2` は署名のある claims.knowledge の審査済み手順だけを使用します。該当する scope と groups、approved 状態、期限、互いに異なる owner・reviewer・approver、匿名化と再識別リスクの確認、テスト記録を検査します。旧形式で reviewer がない権限では再利用を保留します。管理者が審査者を確認し、権限を再発行してください。版の撤回や差し替えを検知した場合は再利用先での制作を保留します。案件単位の検査で、全案件を横断する検索は行いません。
- `--templates catalog.json --industry retail` は顧客、業界、共通の順でテンプレートを選びます。カタログは id、version、customer、industry、audiences、profile、accent、required を持つオブジェクトの配列です。共通指定は `*`、色は大文字の RGB 6 桁、必須検査は inputs、sources、formulas です。同順位が複数なら `--template ID@VERSION` を指定します。適用対象は PowerPoint、Word、Excel の配色と構成です。台帳に選択理由と版、内容のハッシュが残ります。

履歴、過去版、保存済みの操作結果、資料の抽出、書き出しの検査では、処理中に署名済みの権限情報が変わると結果を返しません。並列実行時にも送信直前と回答の採用時に確認し、別の担当者に切り替わった処理の回答を採用しません。すでに送った情報の回収はできません。再利用する知見から専門家に渡すのは版付き参照と手順だけです。担当者交代や正常な権限更新の場合にも新しい権限でやり直してください。

## P2　専門家の評価と架空案件の測定（N22・N26）

財務分析の B04、データ分析の D04、DevSecOps の S06 は第2版です。総保有費用と増分、価格に含む費用と未確認の費用、例外を許さない条件と期限付き例外をそれぞれ区別します。旧版の回答を比較用に保持し、現行版の採点には含めません。

`benchmark-suite --host codex --model MODEL --jobs 2 --max-runs 4 --out NEW_DIR` は架空課題を1役1セッションで評価します。既定の計画は全83役を1回ずつです。`--roles A01 B07`、`--repeat 2` で限定できます。同じ引数に `--resume` を追加すると保存済みの回答を再利用し、指定した回数を上限に残りを実行します。再開のたびに上限を適用し、失敗した試行も課金の可能性があります。

`scorecard REPORT --review-pack NEW_DIR` は現行手順の回答からホスト・モデルを伏せた採点用の資料と空の評価票を作成します。`review.html` は回答ごとに採点でき、ダウンロードした途中結果を同じ画面で再開できます。閉じる前に保存してください。画面で記録した票は回答のハッシュを照合します。従来の手入力票も利用できます。記入済みの分を `--ratings FILE` で読み込みます。両ホストの実行と現行手順の全回答の採点がそろうまで、その役を合格に含めません。

`scorecard REPORT --ratings FILE --review-pack NEW_DIR --pending-only` は採点済みの回答を集計に残し、未採点分だけを次の確認画面に載せます。`current_sessions` は現行手順の回答数、`pending_reviews` はそのうち未採点の件数です。残りが0件なら `NO_PENDING_TRIALS` を返します。現行版と記録された試行で指示文のハッシュが一致しない場合は `TRIAL_PROMPT_MISMATCH` で停止します。

#### AI の採点と人の確認

`--attention-group critical --review-pack NEW_DIR` を使うと、重大な見落としの可能性を指摘した回答から確認できます。続けて `verdict`（合否が不一致）、`failed`（不合格）、`scores`（得点差のみ）、`remainder`（その他の未採点）を指定します。この順に1回答を一つの組に割り振ります。[5組の分担方法](quality.md)に沿って `pending_by_reason` の総数を確認してください。`disagreements_by_field` は項目別の不一致件数で、1回答が複数の項目に含まれます。`regression_comparisons` が0の場合、改善や悪化は判定できません。

`--bill-template NEW_FILE` で請求の根拠がない試行だけを所有者用の記入票に書き出せます。根拠がある分だけ記入し、未記入行を除いて既存の明細と合わせてから `--bills` で渡します。0円は実際に無料と確認できた場合に限ります。

`scorecard REPORT --ai-ratings FIRST --ai-ratings SECOND --ratings HUMAN --attention-only --review-pack NEW_DIR` は、現行版のうち人が未採点で、AI の採点が割れた回答か、1件でも不合格判定のある回答を抽出します。重大な見落とし、合否の不一致、不合格、点差のある項目数の順に優先します。採点画面では AI の点数、理由、採点者名、モデル名を伏せます。対象がない場合は `NO_ATTENTION_TRIALS` を返します。

`--ai-ratings` の JSON は試行 ID ごとに1件の採点票または配列を持ちます。各票に `kind` を `ai` と明記し、`reviewer`、`answer_digest`、4項目の点数、`critical` を指定します。異なる担当者が他の採点を見ずに判定してください。同じ評価者の重複と試行のハッシュ不一致は拒否します。名前の照合だけで独立性は保証できません。AI の結果は `ai_review` に分離し、人の合格役数や採点件数には含めません。人の採点には `--ratings` を使い、出所を明記する場合は `kind` を `human` とします。

`--bills FILE` は試行 ID ごとに `{"yen":120,"source":"invoice line 1"}` を持つ非公開の JSON を読み込みます。各明細に請求の根拠が必要です。評価票と金額が矛盾する場合は停止します。すべての試行の明細がそろうまで `invoice_total_yen` は null です。効果測定でも料金の欠測や観測期間の不足などが一つでもあれば、業務実績としての報告を保留します。

`--ratings FIRST --ratings SECOND` のように分担した採点票を併用できます。同一試行の同一内容は一度だけ集計し、異なる判定は `RATING_CONFLICT` として止めます。回答に必須の記述や根拠が欠けている場合も受け付けません。モデル・手順ごとの採点が完了した試行群を入力順に比較し、各観点の平均低下と重大な見落とし率の上昇を報告します。

```sh
nexusmith scorecard reports/*/results.json reports/implementation-20261225/trials.json
nexusmith outcomes tests/fixtures/outcomes.json
nexusmith outcomes --template private-measurement.json
```

測定票には、同じ成果物を対象にした比較条件と品質・商談の定義を先に記入します。案件ごとに匿名 ID と比較可否、人の工程別実働分、モデル実行分、待ち時間、費用、重大な見落とし件数、品質点を入力します。前年と当年の各期間は開始日を含み、終了日を含みません。初回提案、商談の各 ID は両期間を通して一意にし、同じ商談の再記録は同じ ID と内容にします。該当なしの配列は空にします。未記入票には実測値を入れていません。

`targets` は入力値の計算結果です。業務目標の報告には `verified_targets` を使います。架空案件、件数や費用の不足、観測未了、実績として指定した未来の集計日などでは判定を null にします。期間の重なりと期間をまたぐ同一 ID は入力エラーです。

架空案件の費用合計は `simulated_yen` のみに表示し、`measured_yen` は null にします。実績用の入力では逆に `simulated_yen` を null にします。対象件数が足りない場合や費用に未入力がある場合はどちらも null です。記録済みの0円と未入力は区別します。請求明細の真正性は別途確認してください。

- `benchmark A01 --host codex --model MODEL --repeat 2 --out NEW_DIR` は同一の架空課題を外部モデルで繰り返します。Claude Code は `--host claude` です。費用が発生する場合があります。出力の trial ファイルを古い順に scorecard に渡します。
- `--ratings ratings.json` では trial の id をキーに reviewer、accuracy、evidence、challenge、scope、critical、任意の yen を指定します。各観点は重大な誤りまたは欠落が0、部分的な充足が1、十分な回答が2です。重大な見落としがなく、全項目1以上、合計7以上を個別試行の合格とします。未評価は合格に含めません。複数試行では同じ課題・担当・ホストごとにモデルと手順の版別の平均、ばらつき、低下した項目を出します。
- 架空3案件の集計では調査、制作、確認、修正の人の実働を比較します。AI の実行と待ちは別に集計します。品質は正確性、追跡可能性、代替案、編集性を各25点で評価します。商談化は初回提案から90日未満に営業責任者が有効と判定した商談を数え、同じ ID の商談を重複させません。3件未満、観測期間不足、対象月の違い、料金の欠測を区別します。
- `duplicate_records` は期間内の入力で除いた重複件数です。同一 ID で提案先の対応、商談日、有効判定が異なるときは集計を止めます。`conversion_change_points` は比較可能な2期間の商談化率の差をパーセントポイントで示し、比較できない場合は null とします。

## P2　試作品と配布候補（N23〜N25）

リポジトリのルートで Python 3.11 と 3.14 の新規環境ごとに、同じソースから wheel と配布候補を作り、以下の検査を行えます。Trivy の DB は事前に更新し、両環境で同じものを使います。出力は非公開領域に保管します。

```sh
umask 077
python -m nexusmith candidate . --check "$candidate"
python -m checks.release_scan "$candidate" "$wheel" "$cache" > "$report"
```

検査項目は ZIP と wheel の実装・同梱データ・MIT 表示、PNG の読み書き、SBOM と導入済み依存物、Trivy の検査範囲です。両環境で候補 ZIP の SHA-256 と DB の版・更新日時を照合し、すべての指摘と `affected_pillow` を確認します。検査の完了は配布許可を意味しません。実行環境の互換性、権利確認、指摘解消の証跡を別途確認します。

`python -m checks.pillow_watch` は [GitHub の勧告](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) と [PyPI](https://pypi.org/project/pillow/) の公開情報を確認します。既定ブランチへの導入後は GitHub Actions から毎日と手動で実行できます。対象範囲、修正版、勧告の撤回、最新リリースの変化や取得エラーを検出するとジョブが失敗します。正常終了は監視対象に変更がないことを示します。配布の解除には両環境での依存物更新、回帰試験、候補 ZIP と SBOM の再作成、再検査が必要です。

導入スクリプトは依存物とスキルの検査に成功した後に限り、導入先と対応する完了記録を一時ファイルから置き換えます。中断直後や記録が一致しないときは未完了の環境を起動しません。旧版を保持し、新しい導入先で `sh scripts/nexusmith setup` をやり直します。完了記録は署名や全ファイルの検査を代替しません。

配布判定では両ホストで Python 3.11 と 3.14 の導入記録を照合します。追加の Python 版も両ホストで確認します。スキャナーが既知の指摘を返さなくても、いずれかの環境の SBOM に勧告対象の Pillow が含まれる間は配布を保留します。

検査記録と同じディレクトリに、`scan.report` が指す JSON と環境ごとの `sbom-3.11.cdx.json`、`sbom-3.14.cdx.json` などを置きます。JSON の `sha256` は ZIP の SHA-256 です。`scans` の各要素に `runtime`（例 `3.11`）、`created`、`tool`、`sbom_sha256`、検査ツールが認識した版付き PURL の配列 `packages`、指摘の配列 `findings` を記録します。検査対象はホスト一覧の Python のメジャー・マイナー版から決めます。

ZIP と SBOM の対応、PURL の欠落・余分・重複・版違い、環境の過不足を検査します。実行中の Python については、導入済みの依存物とも照合します。各対象環境で同じ検査を実行してください。報告書を読めない場合も `verification.json` の `scan.coverage_errors` に理由が残ります。検査範囲が一致しても、未解決の脆弱性、利用条件、由来、同梱内容は独立に判定します。Pillow 13.0.0 以下は CVE-2026-137940 のため保留します。

`candidate ROOT --out NEW_DIR --evidence FILE` は同じ ZIP の SHA-256 に対応する検査記録を照合します。再確認は同じ入力で `candidate ROOT --check NEW_DIR --evidence FILE` を実行します。入力は管理された検査環境から取得してください。必要項目は `sha256`、`hosts`（例 `codex@0.172.0/macos/python3.11`）、`old_cases`、`runs`、`scan` です。各組み合わせで `install`、`upgrade`、`recover`、`rollback` の証跡が必要です。未確認項目や未解決の指摘は保留します。プロジェクトには MIT License を採用し、候補 ZIP と Python パッケージに許諾文を収録します。商標出願は行わず、名称調査は保留しています。このコマンドは外部配布を行いません。

```sh
nexusmith demo --case bakery --media --out "$work/bakery"
nexusmith prototype "$work/bakery" --out "$work/explorer"
nexusmith prototype "$work/bakery" --check "$work/explorer"
nexusmith candidate . --out "$work/candidate"
nexusmith candidate . --check "$work/candidate"
```

試作品は平文です。index.html をローカルで開き、前提を変更します。画面の試算は近似で、元の台帳と媒体を上書きしません。承認済みの変更を反映して制作した後は、新しいディレクトリに再出力します。比較動画と OBJ は指標の大きさを表現し、処理の流れは試作品の上部に示します。scene.json、links.json、WebVTT、動画、OBJ、HTML と照合用ハッシュを保存します。

配布候補は許可したファイルで組み立て、プラグイン ZIP、ファイルと依存関係の一覧、実行環境から取得した SBOM、検査記録を保存します。`--check` では同じソースと環境から再構築して照合します。照合成功は配布承認を意味しません。別途、脆弱性と由来、ライセンス、同梱内容、ホスト別の更新と復旧、名称の扱いを確認します。

更新は旧版を残して別の場所で `sh scripts/nexusmith setup` を実行します。完了印がない環境は起動できません。移行前に履歴と全ファイルを保全し、複製で resume と verify を実行します。失敗時は新版で書き込みを続けず旧版と元の案件に戻します。暗号化案件や新版で変更した案件を旧版が読めるとは限りません。
