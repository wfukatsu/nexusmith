# 専門家の採点と試行ごとの費用照合

回答の品質と請求額は独立に集計します。人の採点がない回答、AI だけが評価した回答、回答が残らなかった試行は、人による合格数に含めません。

採点用の `answers.json` は対象の役だけを `guides` に収録します。`review.html` でも同じ版の問い、手順、確認項目、担当範囲と成果物を原典と一緒に確認できます。役割定義上の内部担当と、顧客側の決裁権限を区別してください。改訂前後をブラインドで比較するときは、両版に共通する担当範囲を事前に固定します。後で採点者に提示する情報を増やして再採点した場合は、当初の判定と分けて記録します。

## AIによる新旧比較と条件付き承認

`judge` は個人環境にある架空の専門家回答を1組ずつ評価します。対象は同じ役・同じ生成ホスト・同じ案件の旧版と新版です。両版を現在の共通の役割定義で確認します。既定ではAIが合格候補を選んでも正式な採点に加算しません。

### 入力と実行

`benchmark` の2件の試行を使う場合は、非公開の作業ディレクトリの下に入力を作ります。役、生成ホスト、生成モデル、案件、試行IDの重複、手順の版と指示文を確認します。旧版の役割定義が異なる場合は当時の `roles --guides` の出力を `--previous-guides` で指定します。この変換は組み込みの英語の架空案件用です。

```sh
nexusmith judge --from-trials "$old_trial" "$new_trial" --out "$private/input"
nexusmith judge --preflight "$private/input/pair.json"
```

手元の架空例を使う場合は、次の項目を持つJSONを作ります。リポジトリの `tests/fixtures/judging/` に金額の誤り、アクセシビリティの検査不足、その修正版があります。

| 項目 | 内容 |
|---|---|
| `fictional` | 真偽値の `true` が必要。実データを自動判別する機能はありません |
| `language`, `role`, `host` | `en` または `ja`、登録された役のID、生成元の `codex` または `claude` |
| `sources` | 資料IDから原典の文字列への対応。1〜32件。各8〜8,000文字 |
| `baseline`, `candidate` | それぞれ `finding`, `counterexample`, `missing`, `escalation` の4項目と、資料IDの配列 `refs`。各回答は40文以内 |
| `calculations` | 各回答で必要な場合に付ける計算の配列。各式に2つの `operands`（各 `ref` と `value`）、`operation`、結果の `value` と `unit` を指定。数値は桁区切りなしの十進文字列 |

`--preflight` は入力と計算をローカルで確認します。`add`, `subtract`, `multiply`, `divide`, `percent`（左辺÷右辺×100）を有理数で検算します。原典にある値と結果の表記・単位も調べます。所見に引用元にも計算結果にもない数値があれば保留します。単位変換、丸めの推定、同じ値の意味や前提の選択は自動では保証できません。

次の最初のコマンドだけが外部モデルを呼びます。個人環境で新たに作成した架空データに限定してください。両モデルに指定した原典、回答、役割定義を送信します。組織認証の設定がある場合は実行できません。上限が10未満なら開始せず、再試行も行いません。出力先は新しい所有者専用ディレクトリです。

```sh
nexusmith judge --live "$private/input/pair.json" --out "$private/run" --max-calls 10
nexusmith judge --check "$private/run"
nexusmith judge --check "$private/run" --ratings "$private/ratings.json"
```

実行時は生成元・新旧の別・過去の採点を採点依頼から外し、Codex（`gpt-6.2-astra`）とClaude（`sonnet`）が各回答を各2回採点します。Codexは別に各回答を1回ずつ原典と照合します。句読点や改行で分けた文に番号を付け、支持・矛盾・情報不足・提案等の区別を求めます。原典を使うときは資料IDと連続した8〜180文字の引用を照合します。1文に複数の主張がある場合は最も根拠の弱いものを扱います。引用の存在と解釈の妥当性は別に検証してください。

再検査時は実行前の記録、各結果、原典、指示文、回答形式、役の定義、保存集計の対応を確認します。欠落や変更、不正な引用があれば停止します。失敗した実行のファイルは上書きせず、新たに試す場合は別ディレクトリを使います。個別の理由と修正案は `candidate-source.json` 等の非公開記録に残ります。

### 判定と個別採点

| `verdict.action` | 意味 |
|---|---|
| `correct` | 計算または表示に再現できる誤りがある |
| `hold` | 重大指摘、裏付け不足、未引用の資料や数値、必須の検討漏れがある |
| `review` | 合格条件を満たさない、または観点別の点数低下がある |
| `candidate` | 4回の採点と原典照合で合格し、新旧比較で各観点の低下がない |

1回ごとの合格条件は4観点すべて1点以上、合計7点以上、重大指摘なしです。観点別の低下は4回の採点の平均と原典照合の点数を別々に比べます。コマンドの正常終了は検査処理が完了したことを示します。判定には必ず出力の `verdict.action` と `quality_decision` を使ってください。

人の並行評価には実行フォルダの `review.html` を使います。AIの意見を先に見せず、旧版と新版を伏せたまま採点し、ダウンロードしたファイルを実行フォルダの外に保管します。`--ratings` にはこの個別採点だけを指定できます。一括指定、AI採点、別の回答の入力は拒否します。片側だけの場合は比較を保留し、人の採点が両方そろうと合否の一致、誤った合格、再確認の過不足を集計します。重大な誤答がなければ見逃し率は `null` です。

開発環境で過去の専門家試験を再集計するには `python -m tests.source_review "$study" --check "$source_run" --paired --ratings "$individual"` を使います。個別採点がない場合は `--ratings` を省略します。この方式の記録には文ごとの原典引用がないため、承認の検証用には使えません。

### 自動承認を適用できる範囲

既定の `quality_decision` は合格候補なら `shadow`、それ以外は `withheld` です。個別採点がある場合は `awaiting_other_side` または `human_recorded` を返し、AIで上書きしません。

評価済みの範囲に限り、`judge --check "$private/run" --approve-with "$private/audits.json"` で自動承認の判定を有効にできます。監査リストは `[{"run":"audit-01","ratings":"audit-01-ratings.json"}]` の形式です。相対パスはリストの親を起点とします。件数の自己申告は使わず、過去の各実行と両側の個別採点を再検査します。

- 対象と同じ役・役割定義・生成ホスト・言語・採点モデル指定・判定手順の記録だけを使います。資料の本文を大文字小文字・空白・順序の違いを除いて比較し、同じ資料一式の重複や判定対象との重複を拒否します。
- 初期設定では、無作為に監査した合格候補59組以上と、人が重大な誤りを認めた比較先59組以上を必要とします。人の不合格をAIが合格候補にした例が1件でもあれば承認しません。独立な試行で誤りが0件のとき、各比率の片側95%上限を5%未満にするための試行数を採用しました。2指標を合わせた精度保証ではありません。
- 適格な場合も、原典の識別値に基づく約10%は毎回同じ対象を `audit_due` として監査に回します。残る合格候補だけを `ai_approved` とします。追加監査は後続のリストに含めます。
- この判定は架空案件の専門家回答の比較だけが対象です。正式な採点票、役割定義、案件の承認、配布可否、外部送信は変更しません。ローカル記録の真正性、確認者本人の認証、無作為抽出、案件の独立性、言い換えによる重複、モデル別名の実体までは検証できません。検証対象の領域やモデル実体が変わったら新しい監査を行います。

## 受入条件と並行試験の判定を比較する

AI 駆動開発（A06）、DevSecOps（S06）、IT ロードマップ（I03）の旧版と改訂版で、同じ架空の6記録を評価します。2ホスト、3役、新旧で計12回起動し、各回が6記録を判定します。新旧の比較単位は役とホストの組です。

実モデルを使う場合だけ、新しい非公開フォルダを指定して次を実行します。起動には費用が発生する場合があります。組織認証設定が有効な場合は実行できません。

```sh
python -m tests.trial_review "$private_dir/acceptance" --live
python -m tests.trial_review "$private_dir/acceptance"
```

2行目は保存した回答で再検査します。正解表はモデルに渡しません。合否・未確認の一致、同じ記録に引用が実在すること、理由の記載を機械検査します。引用が結論を十分に支えるか、説明が適切かは人の確認が必要です。以前の集荷案件の再検証では当時の手順を使い、保存した基準値を照合します。

## 架空案件で助言の効果を測る

リポジトリの開発環境で `tests.advice_study` を使います。配布 ZIP にはこの試験を含めません。通常の自動テストは模擬応答で動きます。次のコマンドは課題と正解表の検算、誤答や失敗を含む集計、記録の再検査を行います。

```sh
python -m unittest tests.test_decision_cases tests.test_advice_study
```

実モデルで新たに試す場合だけ `--live` を付けます。個人の非公開領域の下に、毎回新しい出力先を指定します。Codex と Claude Code の両方に、組み込みの架空データと担当手順、再検討時には同じ試験で得た回答を送ります。個別案件の資料を指定する機能はありません。組織の認証設定がある環境では実行を拒否します。

```sh
python -m tests.advice_study --live --out "$private_dir/first"
python -m tests.advice_study --live --holdout --out "$private_dir/holdout"
python -m tests.advice_study --live --stress --out "$private_dir/stress"
```

初回3案件、計算規則と担当の組合せを変えた追加3案件、処理件数を増やした負荷試験1案件を別々に扱います。1案件あたり2ホストで計10試行です。毎回、正解・入力・手順・回答形式を先に固定します。統括の初回案と2役の助言を独立に取得し、同じ初回案を統括が助言なし、匿名の助言ありで別々に再検討します。正解表はモデルに渡しません。試行記録や回答の原文は非公開で保管してください。

```sh
python -m tests.advice_study --check "$private_dir/first" --require-exact
python -m tests.advice_study --check "$private_dir/holdout" --holdout --require-exact
python -m tests.advice_study --check "$private_dir/stress" --stress --require-exact
```

`--check` はモデルを呼び出さずに入力を再構成し、手順や正解表、要求のハッシュ、保存済み集計との一致を確認します。指示文やモデル指定を変えた後に旧記録を検査する際は、保存時のコードを使います。新しい回答は別の出力先に保存します。不完全な組や使用量の欠測は終了値1です。`--require-exact` を付けると、採否、条件判定、数値、参照、補足の記入、採用した助言の対応に不一致があれば終了値2です。再検討で直った誤りも初回に記録します。自由記述の正しさや、人による採点の代用には使えません。

| 集計欄 | 意味 |
|---|---|
| `all.leads` | 初回、助言なしの再検討、助言ありの再検討ごとの採否、誤採用、条件の誤り、初回からの改善・悪化 |
| `all.advisers` | 役別の試行、採点可能数、正解数、比較可能数、助言の採用と修正、誤りの持ち込み |
| `missed` / `detected` | 初回で合格・不合格・不明を誤った数と、そのうち担当が数値・判定・根拠を正しく答えた数 |
| `adopted` / `corrected` | 採用した助言 ID と値・判定・参照が対応する数と、発見した誤りをその助言で正した数 |
| `corrected_only_with_advice` | 採用して正したうち、助言なしの再検討でも条件判定を誤った数。因果関係の証明には使えない |
| `tokens` / `worker_ms` | 失敗も含む使用量と各試行の所要時間の合計。並列実行時は壁時計の経過時間と異なる |

`by_host` はホスト別の同じ集計です。比較は5試行の回答がそろった組に限ります。助言単体の正答数は回答を取得できた分を数え、採用や修正とは分けます。分母がない率、欠測を含むトークン合計、未照合の実費は `null` とします。次の個別採点や請求照合に架空試験の結果を転記しません。

## 同じ原典を使って誤りの修正を検査する

統括と助言役が同じ原典を読める条件で、最初の判断を統括が自分で見直す場合と、助言を受けて見直す場合を比較します。両者には同じ初回回答を渡します。後者にのみ匿名の助言を追加し、助言役同士は互いの回答を見ません。

次の4案件は繰り越し料金、停止区間の重複、集計対象の訂正、窓口の待ち人数を扱います。追加3案件では期間や重複を増やします。実行先は新規の非公開ディレクトリです。上の2行は順に40回、30回の実モデル呼び出しが発生します。下の2行は保存済み記録を再検査するだけです。

```sh
python -m tests.advice_study --reconciliation --live --out "$private_dir/reconciliation"
python -m tests.advice_study --expanded --live --out "$private_dir/expanded"
python -m tests.advice_study --reconciliation --check "$private_dir/reconciliation"
python -m tests.advice_study --expanded --check "$private_dir/expanded"
```

| 指標 | 分母と判定 |
|---|---|
| `detection_rate` | 統括が初回に誤った条件判定のうち、担当が数値、判定、参照先を正しく報告した割合 |
| `correction_rate` | 担当が発見した誤りのうち、統括がその助言の採用を明示し、正しく直した割合 |
| `introduction_rate` | 初回に正しかった条件判定のうち、助言後に誤った割合 |
| `harmful_adoption_rate` | 同じ分母のうち、誤った助言の採用を明示し、実際にその誤りを持ち込んだ割合 |

率は分母が0なら `null` です。全5回答がそろった組で比較します。最終採否の変化は `decision_changes`、各役の数値・判定・出典を含む一致の変化は `measure_changes` に分けています。`assisted_only_repairs` は助言を受けた側だけで直った件数です。両方で直った `both_repaired` とは区別します。この比較だけで助言が原因だったとは判定できません。

## 追補資料の範囲と助言役の数を分けて確かめる

`tests.domain_study` は4件の架空案件を両ホストで調べます。各助言役が受け取るのは担当する1項目の初期値と追補だけです。統括には条件に応じて資料と助言を渡します。モデルに正解を渡しません。実行には個人用の非公開ディレクトリを指定します。以下は上から順に96、64、64回の実モデル呼び出しが発生します。

```sh
python -m tests.domain_study --live --out "$private_dir/standard"
python -m tests.domain_study --live --mode routed --out "$private_dir/routed"
python -m tests.domain_study --live --mode shared --out "$private_dir/shared"
```

初回は統括単独の2条件（初期資料のみ、全追補あり）と、助言6役、8役を比較します。後の2条件は追補の登録に応じて6〜8役を選びます。`routed` は選んだ役の追補だけ、`shared` は全追補を統括が読める前提です。後者は統括の閲覧権限がある場合を模擬します。

既存の記録は次の手順で再検査できます。モデルの呼び出しはありません。入力と採点表、要求、回答形式、集計結果を照合します。読み直す場合は実行時のコードと手順を使います。

```sh
for mode in standard routed shared; do
  python -m tests.domain_study --check "$private_dir/$mode" --mode "$mode"
  python -m tests.domain_summary "$private_dir/$mode" --mode "$mode"
done
```

集計の `correct` は全資料に基づく採否、`exact_visible` は渡した資料内での採否・値・参照先、`exact_complete` は全資料での同じ検査です。後二者では判断理由の記入も求めます。理由の内容には別途、人の確認が必要です。情報が足りず資料内では正しい判断と、渡された数値の誤読を区別します。未完了の組や使用量の欠測があると終了値1を返します。誤答を含む試験でも記録を再現できるため、終了値だけで判断品質を判定しないでください。

## 個人の検証と独立評価を分ける

架空課題の検証では、実行した役・ホスト・手順の版、採点の方法、未実行・未採点・比較不能の件数を記録します。個別採点と一括指定は別ファイルに保存します。通常の `scorecard` は採点方法を問わず集計するため、次の2通りで集計します。

```sh
nexusmith scorecard "$campaign_dir" --ratings "$individual"
nexusmith scorecard "$campaign_dir" --ratings "$individual" --ratings "$bulk"
```

1回目の `passed` が両ホストの現行回答を個別に確認できた合格役です。2回目は一括指定を含む参考値です。同じ回答を再審査したら、一括指定からその回答を取り除いてから個別採点を追加します。旧版と現行版の比較に使うのは両方を個別に採点した組です。`regression_comparisons` が0の場合、悪化を判定できません。

## 改訂前後の自動検査

採点済みの比較元を固定するには、通常の報告に加えて `--regression-baseline` を指定します。改訂前後を分けて保存し、それぞれの試行 ID に対応する個別採点票を使います。例のパスは非公開の検証用ディレクトリです。

```sh
nexusmith scorecard "$candidate_dir" --regression-baseline "$baseline_dir" \
  --ratings "$baseline_ratings" --ratings "$candidate_ratings" > "$private_dir/comparison.json"
```

通常は両側の入力に現れた役の和集合が対象です。役ごとに Codex と Claude の両方を求め、同じ課題・役・ホスト・モデルを一組にします。各側で手順とプロンプトの版を一つにそろえ、候補側には現行版を使います。同じ手順の再試験でも比較できます。試行 ID の使い回しはできません。

**全83役を対象にするとき**は、各役・各ホスト・各版の試行数を事前に1〜10回で決め、`--regression-all-roles` に渡します。次は1回ずつ、166組で計332回答の例です。

```sh
nexusmith scorecard "$candidate_dir" --regression-baseline "$baseline_dir" \
  --regression-all-roles 1 --ratings "$baseline_ratings" --ratings "$candidate_ratings"
```

現行の役一覧を使うため、比較する両側で同じ役が欠けても `missing_host` に残ります。各役・ホストは比較の両側で同一のモデル指定に固定します。複数モデルの混在、試行数の過不足、個別採点の記録がない場合も通過できません。`required_groups` が必要な組数、`repeats_per_side` が片側の試行数です。

`review.html` で1件ずつ記録すると、その回答に `"review_method": "individual"` が付きます。JSON の採点票は空欄から始め、個別確認した回答にのみこの値を記入します。一括指定には `bulk` を使います。採点方法の記録がない旧票を一律に個別採点に変更しないでください。再開時に取り込んだ票の採点方法は、個別に再記録するまで維持されます。この項目は採点者による申告です。

判定には `regression_check` を使います。通常の `regressions` は引き続き入力順の集計です。自動検査では両側を分けて次の項目を検査します。

| 出力 | 読み方 |
|---|---|
| `compared` | 両側で全回答の採点がそろった組数 |
| `gaps` | ホスト・照合相手の不足、版の混在、旧版の候補、未回答・未採点、回答の指紋がない採点票 |
| `declines` | 正確性・根拠・反証・担当範囲の各平均の低下、または重大な見落とし率の上昇 |
| `failed` | 候補側に不合格の回答がある組 |

比較可能な組があり、欠落・悪化・不合格がすべて空なら `passed=true` で終了コードは 0 です。いずれかが残れば 11 で停止します。改変された回答や重複した試行は入力エラーになります。AI 採点だけでは通過しません。採点者の独立性や一括指定の有無は自動判別できません。

リポジトリの CI では、83役と両ホストの模擬回答で検査そのものをテストします。実モデルの呼び出しや人による再採点は発生しません。

### 同じ手順の再試験で確認候補を抽出する

開発用の `tests.role_recheck` は同じ課題・同じモデル指定で実行した2回分を比較します。既定では手順も同一であることを検査します。各回、全役に各ホスト1回答が必要です。入力は `benchmark_trials` に回答を格納した非公開 JSON と、両回の回答を対象にした2者の AI 採点票です。採点票は `scorecard --ai-ratings` と同じ形式です。

```sh
python -m tests.role_recheck "$private_dir/baseline.json" "$private_dir/candidate.json" \
  --ai-ratings "$private_dir/grades-codex.json" --ai-ratings "$private_dir/grades-claude.json"
```

改訂を含む場合は、改訂前に保存した全役の `roles --guides` の出力を `--baseline-guides "$private_dir/archive.json"` で追加します。旧回答は保存版、今回の回答は現行版の指示文と照合します。同じ版で内容が変わった場合や、新旧が逆転した場合は集計できません。`revised_pairs` は手順を改訂した組数です。共通の採点基準で比較するには、採点時にも両回の回答に同じ担当範囲を添え、生成元と版を伏せてください。

その後さらに手順を改訂した場合も、`--candidate-guides "$private_dir/candidate-guides.json"` で比較当時の新版を指定して再集計できます。旧版、当時の新版、インストール済みの現行版の順に、各役の版番号が同じなら定義の一致を、異なるなら昇順であることを確認します。両回とも、実行時の指示文の指紋が指定版と一致する必要があります。

このコマンドは保存済みの記録だけを読みます。手順や回答の指紋、採点者の組合せが一致しない場合、試行 ID の重複や未採点がある場合は集計を止めます。`review` は、今回の重大な見落としの指摘、双方の不合格、合否の相違、または採点項目の平均低下があった役とホストです。対象役を絞るための参考情報なので、実際の退行や人による合否の確定には使えません。

対象を限定する場合は `--roles D01 D05 D10` のように対象役を明示し、各回ともその集合だけを収めた試行と採点票を用意します。両ホストの回答がそろわない場合や重複した役は受け付けません。結果の `evaluated_roles` が対象役数です。`all_roles` が偽の場合は対象を絞った評価であることを明記してください。

### 採点者による判定の違いを調べる

前回と同じ課題と採点基準を使い、回答の生成元と版を伏せて採点します。新旧の各回答は両方の採点者が独立に読み、同じ役の回答は異なる回に振り分けます。採点後に `--reviewer-hosts` で Codex、Claude の順に採点票の識別名を指定すると、回答を作ったホストと採点したホストの組合せを集計できます。識別名とホストの対応は実行記録で確認してください。

```sh
python -m tests.role_recheck "$private_dir/baseline.json" "$private_dir/candidate.json" \
  --baseline-guides "$private_dir/archive.json" \
  --ai-ratings "$private_dir/grades-codex.json" --ai-ratings "$private_dir/grades-claude.json" \
  --reviewer-hosts blind-codex blind-claude \
  --previous-remits "$private_dir/previous-remits.json" \
  --previous-ratings "$private_dir/previous-codex.json" --previous-ratings "$private_dir/previous-claude.json"
```

`panel` は手順を改訂した役と据え置いた役を分けて、両者合格、同じホストだけが合格、別ホストだけが合格、両者不合格の件数を示します。重大指摘は別に数えます。別ホストの判定だけを見たときに改善した組と悪化した組も確認できます。これだけで自己評価の偏りや改訂の因果効果は判定できません。

以前の採点と比較する場合は、比較元の回答だけを含む以前の採点票と、当時採点者に渡した担当範囲のカタログを用意します。両方のオプションを省くと、この比較を行いません。`same_answer_same_remit` は、回答の指紋・採点者が一致することを検査し、前回と今回で担当範囲の定義が一致した回答について、同じ採点者の合否や重大指摘の変化を数えます。定義が変わった件数を分母から除きます。いずれも人による個別採点や承認には使いません。

### 複数の分野を横断する編成の比較

開発用の `tests.routing_study` では、単純な請求照合2件と、費用・現金支出・利用許諾・重複決済・検証率・障害時の容量を照合する4件を `--portfolio` で実行します。`--sensitivity` はこのうち3件で別見積・検証率の仮定から補足確認を予約します。判定、各値、合否、引用IDの集合を照合します。IDの順序は問いません。引用の重複や欠落は誤りです。

```sh
umask 077
python -m tests.routing_study --portfolio --live --out "$private_dir/portfolio"
python -m tests.routing_study --portfolio --check "$private_dir/portfolio"
python -m tests.routing_study --sensitivity --live --out "$private_dir/stress"
python -m tests.routing_study --sensitivity --check "$private_dir/stress"
```

`--live` は両ホストに架空の資料を送信し、利用料金が発生し得ます。`--check` は保存済み試行を照合します。初回の見積と確認済み資料を分離し、編成決定には初回の情報だけを使います。比較対象は正解を定義した助言と統括に限ります。固定編成と自律編成は共通する助言を共有するため、実際の試行総数には `unique` を使います。全文の妥当性や最終承認は別に確認してください。

役の手順を改訂した後で過去の比較を再集計する場合は、`--check` に `--archived-protocol` を加え、比較当時に公開した集計の `protocol` 値を指定します。たとえば[前回の集計](../reports/decision-review-20261228/summary.json)では `portfolio.protocol` と `sensitivity.protocol` が別々に記録されています。指定した指紋を過去の実行計画全体と照合し、手順以外の原典・正解・編成・モデル指定などが現在と同一の場合だけ再集計します。実モデルでの新規実行にはこの指定を使えません。

### 同じ初回案から、再検討と追加助言の効果を分ける

`python -m tests.routing_study --holdout --live --out "$private_dir/holdout"` は文書電子化の新規架空6案件を両ホストで検証します。再照合は `python -m tests.routing_study --holdout --check "$private_dir/holdout"` で行えます。外部には初期の編成用見積と正解表を送らず、各担当に同じ確定資料と担当する問いを渡します。

| 条件 | 統括に渡すもの |
|---|---|
| `solo` | 原典だけで初回案を作成 |
| `control` | 同じ原典と初回案で再検討 |
| `initial` | 原典と初回案に、初回配置の2役の助言を追加 |
| `adaptive` | さらに、代替の見積・検証率で合否が変わる論点の担当を追加 |
| `fixed` | 原典と初回案に、4役全員の助言を追加 |

編成別の起動回数と使用量には前提となる初回案も含めます。実際の総数は初回案と共有する助言を各1回と数えます。試験では編成が同じ場合も別々に回答させ、同条件での差を測ります。採用したと申告した助言について、実際に提供した担当の値・合否・引用の一致を検査します。追加担当の対象項目で、初回編成と統括だけの再検討の両方が誤り、自律編成が正しい助言を採用して正解した場合だけを `supported_extra_repairs` に数えます。最終判断の正解と、各数値・引用の正解は別に集計します。

### 別の案件で手順の変更と採点の揺れを分ける

架空の集荷業務を使い、25役について各ホストが旧版・新版の順序を混ぜて回答します。17役で手順を変更し、据え置いた8役は同じ手順で別々に回答します。比較元の手順は改訂差分から復元して全役の指紋と照合します。保存済みの旧版を使う場合は `--baseline-guides FILE` で指定します。

```sh
python -m tests.dispatch_review --out "$private_dir/dispatch" --live
python -m tests.dispatch_review --check "$private_dir/dispatch"
```

各採点者に同じ原典・共通の担当範囲・匿名の回答を渡し、回答順と匿名記号を変えて再採点します。回答生成100回と採点48回で、合計148回のモデル呼び出しです。`stable_pass` は同じ回答に両採点者が2回とも合格を付けた件数です。`repeat_changes` は同じ採点者が合否を変えた件数です。同じホストだけが合格にした件数と、別ホストだけが合格にした件数も記録します。担当と案件が限られるため、全役の品質判定や人の採点に流用しません。

`--check` に `--details` を付けると、同じ役・ホストの組ごとに安定合格が継続、新規、消失、どちらもなしのいずれかを集計します。`--review-pack "$private_dir/individual"` を付けると、そのディレクトリに未記入の匿名確認票 `review.html` を作れます。人が採点した後は `--check` に `--ratings "$private_dir/individual/ratings.json"` を付けます。別の回答の採点票は受け付けません。片側だけの組は保留し、新旧のいずれかの観点が低下した組、重大指摘が新しく付いた組、新版の不合格を確認します。入力者の本人確認は別途必要です。AI検証時の原集計は書き換えません。

### 安定合格を失った役の再検証

集荷試験の `--check --details` は、改訂した役ごとに安定合格の継続・新規・消失・両方不合格または不安定の組数を `by_revised_role` へ出します。回答や採点理由は出しません。消失のあった検索設計（A05）、製品選定（D09）、セキュリティ（S04）の回答を原典と照合し、架空の別案件で再試験しました。

| オプション | 試験 | 比較する手順 | 回答数 | 採点数 |
|---|---|---|---:|---:|
| `--library` | 図書館の利用更新 | 3役の第3版と第4版 | 12 | 48 |
| `--archive-case` | 公文書の引き渡し | D09の第4版と第5版 | 4 | 16 |
| `--permit-case` | 公園の予約 | D09の第5版と第6版 | 4 | 16 |
| `--workshop-case` | 博物館の講座予約 | 公園試験後の手順と12役の改訂案 | 48 | 192 |
| `--shift-case` | ボランティアの交代 | 同じ比較元と、博物館で安定合格を得た組が増え、失った組のない5役の改訂案 | 20 | 80 |

以下は図書館の例です。ほかの試験ではオプションと出力先を変更します。1行目は両ホストに固定の架空資料を送り、利用料が発生し得ます。2行目は保存済みの結果を再集計して、未記入の確認票を新しいフォルダに保存します。各版の手順はダイジェストで照合します。

```sh
python -m tests.dispatch_review --library --out "$private_dir/library" --live
python -m tests.dispatch_review --library --check "$private_dir/library" --details --review-pack "$private_dir/library-review"
```

同じ役の回答を別の採点依頼に分け、生成元と版を伏せます。各試験では新旧に共通の担当範囲を提示します。1役の試験では採点依頼ごとに1回答です。再採点のばらつきも結果に含め、案件の異なる合格数は合算しません。人の個別採点がない組は正式な回帰判定に使いません。

### 回答の引用を検査し、個別採点の進み具合を確認する

人が採点するときは、案件ごとに別の `review.html` を開きます。製品情報は役割の確認欄で展開できます。途中で終了するときは採点済みの回答をダウンロードします。再開時に版違い、採点済みの回答との競合、個別採点以外の行が一つでもある場合、そのファイルからは何も取り込みません。採点結果と原文は同じ非公開領域で保管します。

```sh
python -m tests.dispatch_review --library --check "$private_dir/library" --details --ratings "$private_dir/library-review/ratings.json"
```

`independent_review` の `pending_pairs` は未採点と片側だけ採点済みの両方を含み、後者の内数が `partially_reviewed_pairs` です。新旧がそろった組だけを `compared` に数えます。低下した組の総数は `declines`、観点別の内訳は `declines_by_dimension`、新版だけに重大な見落としがある組は `new_critical_omissions` です。一つの組で複数の観点が低下することがあります。比較が0組の時点で悪化の有無は判断できません。

原典との対応をもう一度調べる場合、次の1行目は保存済みの試験と匿名の採点依頼を照合してから、架空の原典、共通の役割、匿名回答をCodexに送ります。利用料が発生し得ます。2行目は保存済みの結果だけを検査します。

```sh
python -m tests.source_review "$private_dir/library" --out "$private_dir/library-audit" --live
python -m tests.source_review "$private_dir/library" --check "$private_dir/library-audit"
```

各回答の指摘には、採点時に表示した回答の一つの欄から連続する8〜150文字の引用を求めます。照合できない場合は集計を止めます。役割の版を伏せたため匿名化後だけで一致する引用の数は `masked_only_quotes` に残します。文字列が一致しても、引用の解釈や重大度が正しいとは限りません。この追加評価は1モデルによる1回の評価で、2モデルの反復評価や人の個別採点とは分けます。

博物館と交代の試験は、既定の手順に採用しなかった案も再現できます。両案件で安定合格の消失がなく、追加の原典照合でも合格を失わなかった出典管理（R03）とアクセシビリティ（U06）の改訂だけを既定としました。この選択は今回の試験結果に基づく暫定判断です。

### 初回の最終判断を誤ったときの回復を測る

```sh
python -m tests.routing_study --recovery --out "$private_dir/recovery" --live
python -m tests.routing_study --recovery --check "$private_dir/recovery"
```

架空の配送契約6件を両ホストで検証します。モデル自身の初回案と、繰越または税を落として判断を反転させた試験用の案を分けます。それぞれ同じ案から、助言なし・検証率担当の助言・料金担当の助言の3条件で再検討します。両案で専門家の回答を共有し、合計108回のモデル呼び出しです。いずれの条件でも統括に正解表や試験用の案かどうかを教えません。

初回の誤りを直した件数に加え、正しい初回判断を誤りに変えた件数、誤採用、数値・引用まで一致した件数を確認します。`supported_pricing_only_repairs` は、初回の判断と料金判定が誤り、ほかの2条件でも判断を誤り、料金担当の助言を採用して全項目が正解した件数です。初回の判断ミスがゼロなら修正率は未測定です。試験用の誤りから、実務での発生率は推定できません。

`--recovery --check` に `--details` を付けると、初回案の正答数と条件別の使用量も確認できます。モデル自身の初回案を使う条件はその生成を含み、試験用の案には生成費用を加えません。助言を使う条件は担当者の起動を含みます。条件間で共有した起動があるため、条件別の合計は実際の使用量と異なります。

どちらも `--live` は架空資料での外部モデル実行で、利用料が発生し得ます。実行先には新しい非公開ディレクトリを指定し、回答・採点理由は公開しません。`--check` は保存済みの記録だけで再計算します。前回の `--holdout` の再集計では、[当時の集計](../reports/neutral-review-20261229/summary.json)の `holdout.protocol` を `--archived-protocol` に指定します。

### 繰越のある契約で、モデル自身の誤判定を測る

```sh
python -m tests.routing_study --rolling --out "$private_dir/rolling" --live
python -m tests.routing_study --rolling --check "$private_dir/rolling" --details
```

4件の架空契約を2ホストで検証します。過去2か月の実使用量に基づく最低利用量、3か月で失効する無料枠、月別の段階料金、最低支払額、四半期ごとの課税と、締切までに届いた最新版の検証率を計算します。各年額の上限は正解と同額か1円差です。機械計算した正解は別の実装と固定値で事前に照合します。

初回案はすべてモデル自身が生成します。正解は渡しません。統括と独立に料金担当と検証率担当がそれぞれの数値を求め、同じ初回案を助言なし・検証率担当・料金担当の3条件で再検討します。実行は1組につき6回、計48回です。1行目は外部モデルを起動し、利用料が発生し得ます。2行目は記録を再照合するだけです。

全条件で回答がそろった組で、採否を直した件数・正しい採否を誤りに変えた件数・採否と両指標の値、合否、参照先が一致した件数を別々に数えます。`repair_rate` は初回の採否が誤った組を分母とし、該当なしなら未測定です。料金担当の助言を採用したと申告し、提示された数値、判定、参照先と一致しても、助言による因果効果までは確定できません。手順、正解、採点規則を変えた場合は別の試験とします。

## API 料金の試算を別に表示する

試行ごとの参考額を1つの非公開 JSON にまとめ、`--estimates` で指定します。次は架空の例です。

```json
{
  "basis": "Fictional price list, 2026-12-28, USD/JPY 160, five-minute cache writes",
  "estimated_yen": {"attempt-one": "0.125", "attempt-two": "2.033"}
}
```

`basis` には単価表の日付・モデル・為替・キャッシュ条件と仮定を追える参照を記録します。モデルごとに通常入力・キャッシュ読取・書込・出力の重複を除き、各トークン数に対応する単価を掛け、円に換算します。試行IDには請求照合と同じIDを使い、金額は整数部・小数部が各12桁以内の非負の10進文字列で指定します。未確認の試行は省略します。

```sh
nexusmith scorecard "$campaign_dir" --estimates "$private_dir/estimate.json"
```

`api_estimate` は対象ごとの試算件数 `estimated`、不足件数 `missing`、丸め前の円合計 `estimated_total_yen` を返します。対象が0件、または1件でも不足なら合計は `null` です。仮定の説明は結果に出力しません。単価や集計根拠の正しさは別途確認します。

試算は編成や利用量の比較に使えます。支払額・サブスクリプションの追加負担は確定できません。`--bills` と併用しても、試算で請求の欠測を埋めることはありません。請求額の確定には対象全件の明細が必要です。

## 保存済みの検証結果を調べる

```sh
nexusmith scorecard "$campaign_dir" --bill-template "$private_dir/missing.json"
nexusmith scorecard "$campaign_dir" --bills "$private_dir/first.json" --bills "$private_dir/second.json"
```

`scorecard` はローカルのファイルだけを読み、モデルを起動しません。`benchmark` または `benchmark-suite` の出力ディレクトリを指定すると、直下とその1階層下の `attempt-*.json` と `trial-*.json` を照合します。従来の結果ファイルも指定できます。

新しい検証では、モデルを呼ぶ前に試行 ID と対象役、手順の版、課題、指示文、ホスト、モデルを記録します。再試行には新しい ID を使います。応答を保存する前に中断すると、試行記録だけが残ることがあります。実際にプロバイダーへ到達したか、料金が発生したかは明細で確認します。応答がない試行を自動で無料扱いすることはありません。

| 出力 | 意味 |
| --- | --- |
| `attempts`、`sessions`、`rated` | 照合対象の試行数、保存済みの回答数、人の採点数 |
| `billing.without_answer` | 試行記録があり、対応する回答が入力に含まれない ID |
| `billing.without_launch_record` | 回答はあるが試行記録がない ID。旧版の結果や回答ファイルだけを渡した場合も該当 |
| `billing.missing` | 請求の根拠がない試行 ID |
| `billing.current`、`billing.historical` | 現行の手順と過去の手順を別々に集計した費用と未照合件数 |
| `invoice_total_yen` | 入力した全試行の根拠がそろったときだけ確定する合計 |

入力していない履歴や、旧版で実行記録が残らなかった失敗の費用は復元できません。集計の対象は指定した記録に限られます。全期間の支払総額として扱う前に、プロバイダーの利用履歴と照合してください。

## 未採点の回答を重複なく分担する

全件を一人で確認する場合は `--pending-only --review-pack 新規ディレクトリ` を使います。分担する場合は、同じ回答、AI の採点、人の採点を固定して、`--attention-group` だけを切り替えます。回答は上から最初に当てはまる組に入ります。

| 指定値 | 人がまだ採点していない現行回答の内訳 |
|---|---|
| `critical` | AI が重大な見落としを指摘した |
| `verdict` | AI の合否判定が分かれた |
| `failed` | AI の不合格判定がある |
| `scores` | 採点項目に差がある |
| `remainder` | 上記のどれにも当てはまらない。AI の採点がない回答や、合格判定が一致した回答も含む |

```sh
nexusmith scorecard "$campaign_dir" --ai-ratings "$ai_grades" --ratings "$human_grades" \
  --attention-group remainder --review-pack "$private_dir/remainder"
```

`ai_review.pending_by_reason` にある5組の件数の合計は `pending_reviews` と一致します。0件の組には確認票を作りません。`--attention-only` は先頭4組の合計です。`remainder` と同時に指定できません。途中で人の採点を取り込んだときは、同じ入力一式から各組を作り直してください。確認票には回答者のモデル名と AI の判定を表示しません。

## 請求の根拠を用意する

`--bill-template` は未照合の試行だけを含む、所有者用の新規ファイルを作成します。各 ID に対して実測金額と、請求書の明細行を一意にたどれる参照を記入します。以下の値は架空です。

```json
{
  "attempt-one": {"source": "Fixture invoice A line 1", "yen": 120},
  "attempt-two": {"source": "Fixture statement B line 2", "yen": 0}
}
```

0 円は明細で無料と確認した場合に限ります。未確認の行は入力から外してください。複数の試行が合算された明細から個別の金額を推定することはできません。中断と再試行を区別できる根拠を用意してから照合します。明細の参照は非公開で保管し、集計結果には出力しません。

- 同じ試行に同じ明細が複数回指定された場合は一度だけ集計します。
- 同一 ID の金額や参照が異なる場合は `BILL_CONFLICT`、別試行で同じ明細行を使うと `DUPLICATE_INVOICE_LINE` で停止します。
- 不明な試行 ID、負の金額、小数、真偽値、出典のない金額は受け付けません。採点票の金額だけでは費用を確定しません。
- 手順の版、モデル、ホストなどが試行記録と回答で食い違う場合は `ATTEMPT_CONFLICT` になります。

## 手順やモデルの変更後に比較する

旧版の回答を採点する場合は、当時の環境で保存した `nexusmith roles --guides` の JSON を用意します。次の例は、同じ架空課題を実行した旧版と現行版の結果を読み込み、旧版で人の採点が残っている回答だけを別の確認票にまとめます。

```sh
nexusmith scorecard "$old_report" "$current_report" \
  --historical-guides "$previous_guides" --pending-only \
  --review-pack "$private_dir/previous"
```

旧版の役割、版、指示文のハッシュが一致しなければ作成を停止します。複数の旧版がある場合、役割ごとに一つの旧版を指定できるよう入力を分けます。現行版用の `--attention-group` と `--attention-only` は併用できません。過去に回答本文を保存していない旧形式の集計は採点の対象外です。各確認票から保存した採点結果をそれぞれ `--ratings` で指定して再集計します。旧版の採点で現行の未採点件数は減りません。

旧版から新版の順に報告を指定します。回答の比較には同じ役・ホスト・課題の、人による採点がそろった試行群を使います。現行版の人による合否には、両ホストの回答と現行版の全回答の採点が必要です。旧版の合格や AI の採点で不足分は補いません。比較可能な試行群がなければ改善・悪化を判定できません。

採点の進め方は[実装ガイド](implementation.md)を参照してください。架空資料で明細の重複・矛盾・未照合と手順の版を検査するには、`python -m unittest tests.test_quality_costs` を実行します。この試験では実モデルの呼び出しと既存の採点変更を行いません。
