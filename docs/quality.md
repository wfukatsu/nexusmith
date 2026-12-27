# 専門家の採点と試行ごとの費用照合

回答の品質と請求額は独立に集計します。人の採点がない回答、AI だけが評価した回答、回答が残らなかった試行は、人による合格数に含めません。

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
