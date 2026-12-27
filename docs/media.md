# 変更した数値を資料、試作品、3D、映像で照合する

投資判断の架空例で、利益率を30%から25%へ変えます。元の資料は保持します。FFmpeg が必要です。

```sh
nexusmith demo --case bakery --media --out bakery
nexusmith media-set bakery --out before
nexusmith preview bakery AS-002 0.25 --reason "Revised contribution margin"
```

表示された変更 ID と前提を担当者が確認します。以下の大文字の箇所には得られた値を入れます。承認の操作は人が行います。

```sh
nexusmith confirm bakery CHANGE_ID
nexusmith apply bakery CHANGE_ID
nexusmith refresh bakery
```

`media_elements` には図形、段落、セル、図の辺、画面部品、モデル、ショット、字幕の位置ごとに、変更前後の根拠の ID と版が並びます。`update` は表示内容や参照情報が変わる箇所、`keep` は維持する箇所、`review` は対応が失われた場合など人による再確認が必要な箇所です。実際のファイルの変更は `changes` で確認します。同じ大きさのモデルでも、表示値と版が変わると追跡対象です。

工程図の各ノードは根拠台帳の `ledger.json#/flow/nodes/0` などを参照し、工程名のハッシュを版として `@` の後ろに付けます。矢印には始点と終点の参照を記録します。工程名だけを変えると、そのノードは更新、隣接する矢印は再確認となります。金額や利益率だけの訂正では工程図の参照は変わりません。

```sh
nexusmith refresh bakery --apply INTENT
nexusmith media-set bakery --out after
nexusmith media-set bakery --check after
```

`media-set` は現在の検査済み下書きと同じ版の資料、試作用画面、ダッシュボード、無音動画、字幕、モデルと対応表を、社内検討用の新しい平文ディレクトリにそろえます。`elements.json` が根拠の対応表、`media-index.json` が案件・版・ファイルの照合用です。旧版の混入、追加ファイル、手編集、原本の失効があると検証を止めます。更新の途中で失敗した場合は旧版を保持し、原本と権限の回復後に新しい出力先でやり直します。社外へ渡す前には別途[読者別の確認](assurance.md)が必要です。

## 架空例の正解表

| 項目 | 変更前 | 変更後 |
| --- | --- | --- |
| 利益率 | 30% | 25% |
| 悪化時の回収期間 | 21.62か月 | 25.95か月 |
| 24か月以内の基準 | 適合 | 不適合 |
| 業務構成図 | 3工程、2辺 | 同じファイルを維持 |

`python -m unittest tests.test_media_set` は、固定した対象90件と対象外50件の全要素を照合し、字幕混入・処理中断・権限失効も試します。ここでの件数はこの案件に限ります。

## 技術資料の計算過程を調べる

同じ例で計算の途中式まで確認するには、次のコマンドで技術者向けの案件を作成します。上記の訂正手順では案件のパスを `bakery-tech` に、出力先を未使用のディレクトリに変更してください。

```sh
nexusmith run nexusmith/examples/bakery.json --customer demo --project bakery \
  --mode Auto --audience internal --profile technical --media --out bakery-tech
```

下振れ時の回収期間は `E-002` です。根拠台帳の `used_in` から、スライドの図形 `formula.E-002`、Word の計算式の段落 `formula/E-002@2`、分析資料と想定問答のアンカー `formula.E-002` をたどれます。Word の末尾の `@2` は訂正後の版です。変更一覧では版番号を除いた同じ段落を比較し、変更前後の根拠と版を `before` と `after` に記録します。

この例では4媒体それぞれで途中式10件のうち9件が変わり、利益率に依存しない1件は維持されます。技術資料を含む一式では110か所を更新し、54か所を維持します。経営向けと技術者向けで、図形や途中式の数が異なります。旧版の保存済み資料は当時の形式で検証し、存在しない計算式へのリンクを追加しません。

[業務画面の調査・検証](experience.md)と[任意の3Dモデル・ショット別動画](scene-media.md)は独立した入力を使います。別の案件で同じ ID を見つけても自動結合しません。独立した作品を変更する場合は、各作品の根拠対応表、該当画面の再検査、ショットの差し替え、再読み込みを使います。
