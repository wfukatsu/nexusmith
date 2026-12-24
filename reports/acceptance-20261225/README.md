# 残課題17件の実装と検証

2026年12月25日。PR #48 の後に残った17件を、P0、P1、P2 の順に検証しました。[操作手順](../../docs/implementation.md)と[直前の記録](../implementation-20261225/README.md)を併せて参照してください。顧客案件の入力はすべて架空です。

## 実装と残る確認

| Issue | 今回確認したこと | 残る確認、適用範囲 |
|---|---|---|
| [#24](https://github.com/wfukatsu/nexusmith/issues/24) | 調査開始前の金額・回数判定、再分析前の停止、反証と統合に2回分を確保。予算0円、上限直前・一致、回数不足を試験 | モデルごとの上限単価は利用者が指定。プロバイダー側の請求管理は別途必要 |
| [#28](https://github.com/wfukatsu/nexusmith/issues/28) | 架空の更新案で訂正と納品準備を模擬し、対象版を固定したレビュー票の未記入・旧版を拒否 | 人による原典・表示・提言のレビュー、実働時間、手戻りの実測が未完了 |
| [#29](https://github.com/wfukatsu/nexusmith/issues/29) | GitHub の[見積](https://github.com/wfukatsu/nexusmith/blob/63ae9cdc617420475ab08b180ac15fe95003c57b/tests/fixtures/quotes.txt#L3)を取得し、同版での再受領を確認。6サービスの中断・再開・失効を模擬 | Drive、Box、メール、Slack、GitLab の実接続と、各サービスでの実際の権限変更通知は未確認 |
| [#30](https://github.com/wfukatsu/nexusmith/issues/30) | 2ページの PDF で 1210 と (1201)* を識別。2ページ目の値に1ページ目の見出し、JPY、倍率1000、負号、注記を対応付けた。画像版は OCR 信頼度37で確認対象となった | 表・OCR の数値は直接採用しない。段組み、独立した脚注や複雑な結合セルは原典で照合 |
| [#31](https://github.com/wfukatsu/nexusmith/issues/31) | 重複・欠番・参照切れを拒否。法務担当は両ホストとも架空の第2版第7条を特定し、適用法域などを社内法務に照会する形で回答。[回答記録](legal-referrals.json) | 回答が法務の見解として正しいかは有資格者が判断する |
| [#32](https://github.com/wfukatsu/nexusmith/issues/32) | ScalarDB 3.20 と ScalarDL 3.14 の要件、構成、対応範囲、商用サポートの一次資料をコミットに固定。D09 と D05 の判定を分離 | 顧客の契約、個別保証、未掲載の組み合わせは未確認として扱う |
| [#34](https://github.com/wfukatsu/nexusmith/issues/34) | 4工程の移行計画を Word と PowerPoint に反映。依存順、版付き根拠、表示領域を検査。日本語の提案10枚と文書2ページを PDF にして全ページを画像で確認 | macOS の LibreOffice での確認。利用先のフォントと Office で最終確認が必要 |
| [#36](https://github.com/wfukatsu/nexusmith/issues/36) | UX 評価 v1 の所見から根拠、判断条件、提言、資料の位置を特定。未検証の事実、撤回、所見の欠落を保留 | v1 以外は未対応。引用の解釈は人が確認 |
| [#37](https://github.com/wfukatsu/nexusmith/issues/37) | slide-forge のオフライン検査が10枚の仕様を受理。ローカルで編集可能な表を生成し、位置と数値を読み戻した。旧版の入力、値の改変、領域外の表を拒否 | Google Slides での実生成は未実施。外部の検査で図表の選択・情報量に4件、折り返しに2件の注意が残った。手元の出力は全10枚を描画確認。納品候補は保留 |
| [#39](https://github.com/wfukatsu/nexusmith/issues/39) | 許可ファイルを再確認し、実行待ちの取消と再試行を拒否。一時鍵による暗号化、架空の識別文字列の別案件・拒否ログへの混入を検査 | 実運用の 1Password 鍵、保管と削除、外部ホストのログ管理は未検証。実機密情報は対象外 |
| [#40](https://github.com/wfukatsu/nexusmith/issues/40) | 管理環境の発行元設定に照合し、差し替えと権限外の利用を拒否。署名付きのテスト用権限と拒否ログで確認 | 組織の本人認証、権限発行、異動・退職処理、監査基盤との実接続が残る |
| [#41](https://github.com/wfukatsu/nexusmith/issues/41) | 既知の識別子、金額を含む数字、再識別につながる語の組み合わせを検出。架空2案件で失効版の利用先を特定 | 人の匿名化審査を要する。検索対象は閲覧を許可された指定案件のみ |
| [#42](https://github.com/wfukatsu/nexusmith/issues/42) | 媒体別に要素と検査項目を登録。異なる顧客向けに生成した資料と台帳の照合、対象外の媒体の拒否を試験 | 追加した検査項目は人の確認用。任意のテンプレートコードは実行しない |
| [#43](https://github.com/wfukatsu/nexusmith/issues/43) | 全83役の両ホストでの回答と5役の再試行を保存。中断した評価の再開、採点用の匿名化、評価が下がった項目の集計を試験 | 人による採点は全83役で未実施。請求明細を未取得 |
| [#45](https://github.com/wfukatsu/nexusmith/issues/45) | 同じ ZIP を両ホストで検証し、旧版の案件を再開して切り戻した。実際の導入先の依存物を検査 | 未解決の指摘1件。依存物の利用条件、由来、同梱内容の正式確認、組織管理下の移行が残る |
| [#46](https://github.com/wfukatsu/nexusmith/issues/46) | [権利確認票](../implementation-20261225/rights.md)と今回の導入先ごとの SBOM を照合する準備が完了 | 配布ライセンス、対象国・地域、商品・役務区分が未確定。商標調査、責任者の判断と承認後の表示が残る |
| [#47](https://github.com/wfukatsu/nexusmith/issues/47) | [架空3件の集計](outcomes.json)に人の総時間、品質差、観測期間、制約、実績報告に使えるかを明記 | 900分から540分への40%短縮は入力例。1件の費用が欠測。実案件の効果測定は今回の範囲外 |

## 83役の実モデル検証

架空の小売業について、返金の二重処理が発生した試行、成功した要求だけを対象とする費用見積、実測していない削減目標を各役に提示しました。外部の調査・書き込みを許可せず、各試行を独立したセッションで実行しました。[回答と計測記録](trials.json)には試行 ID、手順の版、入力ハッシュ、回答、トークン、秒数を保存しています。

| ホストと指定モデル | 対象 | 受理した回答 | 実行時間の中央値 |
|---|---:|---:|---:|
| Codex / gpt-6.2-astra | 83役 | 88件 | 10.801秒 |
| Claude Code / sonnet | 83役 | 88件 | 10.763秒 |

A01、B07、D09、F10、S06 の5役は両ホストで2回ずつ実行しました。176件すべてが重複返金と要請内容の出典 F-003、F-004 を引用しました。引用の有無から、正確性、反証の質、担当範囲の適切さは判定できません。人による採点は0件です。以前の記録や、別の架空契約を使った法務照会2件はこの集計から除外しています。

保存済みの回答から採点用の資料を作る場合は次のコマンドを実行します。この処理は外部モデルを呼び出しません。

```sh
work=$(mktemp -d)
nexusmith scorecard reports/acceptance-20261225/trials.json --review-pack "$work/ratings"
```

## 配布候補の検証

- [収録ファイルと依存関係](inventory.json)は56ファイルを対象とします。候補 ZIP の SHA-256 は `dc07bb308f9de50dc3a02dd4cbfa6d1e62833f6f012a1c79ad575834cc87ac5d` です。
- macOS 27.3 の隔離したホームで Codex 0.172.0 と Claude Code 2.1.358 に導入し、収録ファイルのハッシュを確認しました。各ホストで Python 3.11.15 と 3.14.7 を使い、旧版 13975bd と 63ae9cd で作成した平文の架空案件のコピーを検査しました。全8通りで新規導入、旧版からの切り替え、再開・検査、旧版への切り戻しに成功しました。履歴と元ファイルのハッシュは変わりませんでした。[互換性記録](compatibility.json)と[配布判定の入力](evidence.json)を参照してください。
- [Python 3.11 の SBOM](sbom-3.11.cdx.json) と [Python 3.14 の SBOM](sbom-3.14.cdx.json) は各導入先から生成しました。Trivy 0.72.0 が認識したパッケージ名と版は各18件すべてが一致しました。両環境で同じ [Pillow のセキュリティ勧告](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) が検出されました。[検査記録](scan.json)に対象版と重大度を残しています。
- 本体コードでは該当する ImageMath の演算を直接呼んでいません。検証時点の利用先では修正版を取得できませんでした。例外承認は行っていません。修正版での再検査と、権利・由来・同梱内容の確認が終わるまで配布を保留します。

検証記録はその時点のソースと導入先に対応します。別の配布物には使い回せません。新しい ZIP を作成したら、同じ検査を行った環境の記録を使ってください。

## 再現用の検査

```sh
python -m unittest discover -s tests
python -m unittest discover -s checks
python -m checks
```

[調査の上限](../../tests/test_discovery.py)、[訂正と再検証](../../tests/test_operations.py)、[情報の取り込みと連携・開示制御](../../tests/test_followup.py)、[権限・評価・効果測定](../../tests/test_rollout.py)を含みます。これらのテストは保存済みの回答と架空の入力を利用します。
