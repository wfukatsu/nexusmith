# 専門家の役割定義を変えたときの再評価

[83役の初回実測](../reports/specialist-matrix-20261230/README.md) · [通常の新旧比較と請求照合](./quality.md) · [基準値](../checks/specialist-baseline.json) · [判定処理](../checks/specialist_regression.py)

開発用の検査です。リポジトリのルートで、プロジェクトの依存関係を導入したPythonから実行します。通常の案件データや人の採点票は読み込みません。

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
