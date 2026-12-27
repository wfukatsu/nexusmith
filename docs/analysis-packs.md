# 専門家の分析資料と法務への照会

専門家に渡す範囲を決め、案件ごとに独立した非公開フォルダを使います。以下は架空の例です。どのコマンドも外部サービスに送信しません。分析資料の出力先は所有者専用の平文です。暗号化された案件から機密情報を抜き出す用途には使いません。

```sh
nexusmith data-strategy --example --out data-v1
nexusmith ai-strategy --example --out ai-v1
nexusmith finops --example --out costs-v1
nexusmith risk-review --example --out risks-v1
nexusmith counsel-review --example --out counsel-v1
nexusmith advice-check counsel-v1
```

`input.json` を複製して入力を変え、新しいディレクトリへ出力します。例えば `nexusmith finops revised.json --out costs-v2` で再計算します。旧版の Excel に直接書いた値は新しい分析には取り込みません。

| ファイル | 内容 |
| --- | --- |
| input.json | 用いた入力。期間、対象範囲、版、単位を確認する |
| assessment.json | 機械判定、保留理由、明細 |
| working-paper.md、working-paper.xlsx | 同じ判定と表を収めた編集用の検討資料。入力文字列は Excel の式として実行しない |
| data-flow.mmd | データ戦略のフロー図を編集するための Mermaid 原本 |
| index.json | 入力と出力のダイジェスト。再検査には同じ実行環境を使う |

`advice-check` は入力から全ファイルを再作成して照合します。索引は改変の発見を助けますが、署名された承認証明ではありません。`assessment` が `held` のときは生成に成功していても判断を進めません。`ok` も公開や契約の許可を意味しません。

分野別の入力は[データ・AI戦略](data-ai.md)と[インフラ費用・セキュリティ](infra-risk.md)を参照してください。例に登場する製品の性能や料金は架空の条件です。実際の製品選定には対象版の一次資料を確認してください。

## 契約の変更と専門家への再照会

`counsel-review` の `versions` は契約の古い版から順に、法域、契約全体の適用範囲、条項ごとの位置と本文を記録します。`requests` には `Q1@1` のような依頼版、対象契約版、条項 ID、確認日、一次資料の箇所、事実、解釈上の疑問、修正案、質問、確認先、回答待ちになる判断を記入します。確認できない法域、範囲、出典は `null` で保留します。回答がなくても進められる棚卸しなどは `preparation` に分けます。

以下は架空の回答を `responses` に追加する例です。

```json
{
  "request": "Q1@1",
  "kind": "simulation",
  "respondent": "Fictional reviewer",
  "answered": "2026-12-16",
  "expires": "2026-12-24",
  "reference": "Simulated reply, paragraph 2",
  "answer": "Include snapshots in the inventory.",
  "conditions": "Internal pilot only",
  "open": ["Confirm deletion evidence for backups"]
}
```

- 依頼と回答の過去版は残し、回答は同じ依頼内で日付順に登録します。質問を改訂するときは `Q1@2` に進めます。
- `as_of` が回答期限を過ぎたとき、本文や位置が変わったとき、質問を改訂したときは、関係する判断を再確認します。契約全体の法域や対象範囲が変われば全件を再確認します。
- `hypothesis` は仮説、`simulation` は模擬回答です。`counsel` も記入だけでは確認済みになりません。組織側の短期署名付き権限で対象案件、回答者、閲覧・法務権限を確認し、`counsel_response` が `digest([project, original_version, request, response])` と一致する場合だけ、回答の証跡を確認済みと表示します。権限の有効性は再検査時にも確認します。
- 架空案件では常に正式な判断を保留します。回答がそろっても契約の解釈、条件を満たしたかの確認、契約の締結や送付は担当者と法務の専門家が行います。
