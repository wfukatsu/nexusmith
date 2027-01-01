# nexusmith

**Think it through. Forge it in every medium.**  
考え抜き、あらゆる形に鍛え上げる。

nexusmith は、顧客の課題分析から提案資料の制作・検証までを支援する、Claude Code・Codex 向けの AI エージェントプラグインです。提言の理由、試算表の数値、スライドの説明を共通の「根拠台帳」に結び付け、前提が変わったときに何を直し、どの判断を見直すべきかを追跡します。

**ローカル版 0.1.0**　Claude Code と Codex のプラグイン、共通 CLI を利用できます。案件ごとの根拠と操作履歴を保存し、編集できる提案一式を作成します。外部サービスの閲覧にはホストのコネクタと利用者の権限を使います。社外送付・公開を自動化する機能はありません。

現在の[個人利用の確認範囲](./reports/personal-20261228/README.md)は、本人だけが読めるローカル領域で架空案件を試すところまでです。組織用の保管庫や認証基盤は不要です。実際の顧客資料や社内情報を扱うには、[利用区分別の条件](./docs/readiness.md)を別途満たす必要があります。

## ライセンス

本プロジェクトは [MIT License](./LICENSE) で公開します。利用・改変・再配布の際は、著作権表示と許諾文を維持してください。第三者の依存物や引用資料にはそれぞれの利用条件が適用されます。

nexusmith の商標出願は行いません。[名称調査は保留中](./reports/implementation-20261225/rights.md)で、既存名称との混同リスクは未評価です。個人で架空案件を試す際に調査は求めません。調査を再開する場合は、提供地域と商品・役務の範囲を決めてから [#46](https://github.com/wfukatsu/nexusmith/issues/46) に結果を記録します。

配布候補の ZIP は [Pillow の既知の問題](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)を含む依存関係の確認が終わるまで保留しています。[監視ジョブ](./.github/workflows/pillow-watch.yml)は修正版や勧告の変化を検出します。

## まず架空案件を試す

Python 3.11 以上を用意し、macOS または Linux で実行します。初回のインストールにはネットワーク接続が必要です。

```sh
git clone https://github.com/wfukatsu/nexusmith.git
cd nexusmith
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/nexusmith doctor
case_dir="$(mktemp -d)/maintenance"
.venv/bin/nexusmith demo --out "$case_dir"
.venv/bin/nexusmith verify "$case_dir"
.venv/bin/nexusmith preview "$case_dir" F-012 100000000 --reason "年間保守費の訂正"
```

`$case_dir/draft-*` に PowerPoint、Word、Excel、draw.io、論点整理、想定問答、根拠台帳ができます。訂正案の表示だけでは保存済みの金額は変わりません。[利用ガイド](./docs/guide.md)に、本人による確認、再作成、検証、別ホストへの引き継ぎの手順があります。

[架空案件3件の通し検証](./reports/fictional-portfolio-20261227/README.md)では、保守契約の見積、パン店の利益率、基幹刷新の移行期間を変えて提案を再計算します。外部モデルを呼び出さずに、3件の判断と根拠を1つの画面で比較できます。

### 図とクイズを使った自己学習教材を作る

Claude Code と Codex で「nexusmith の learning-slides で、動画と実装を調べて初学者向けの教材を作って」と依頼できます。テーマごとに全体図、用語の初出解説、章ごとの実例、指示例、まとめ、クイズと解答を組み立てます。出典はスピーカーノートに記載します。

```sh
course="$(mktemp -d)/course"
.venv/bin/nexusmith learning-slides docs/examples/learning-slides.ja.json --out "$course"
.venv/bin/nexusmith learning-slides docs/examples/learning-slides.ja.json --check "$course"
```

[教材作成ガイド](./docs/learning-slides.md)では、未指定のマスター・デザイン・画風の確認、教材設計、全ページの3観点レビュー、PDF・学習ノート・配布ZIPの作成を説明しています。インストール後は手元の資料でオフライン制作が可能です。Google スライド出力は必要に応じて有効にできます。

### 専門家を並列に実行する

```sh
.venv/bin/nexusmith parallel "$case_dir" --host codex --dry-run
```

案件の論点と成果物から、担当と実行順を表示します。`--dry-run` を外すと、指定したホストに案件の根拠を渡して分析を開始します。Claude Code では `--host claude` を使います。モデルの利用料が発生する場合があります。

助言役が独立に分析し、統括が意見をまとめ、反証担当が弱点を検討します。重大な指摘があれば制作を止めます。確認が必要な段階では、人が承認した後に同じコマンドで再開できます。[新規案件の開始、並列数の指定、失敗時の再開](./docs/guide.md#parallel)を参照してください。

[初回の実モデル検証](./reports/live-evaluation-20261225/README.md)では、予算超過を正しく報告する資料でも制作が止まりました。業務上の判定と資料の問題を分け、[重大度の判定を両ホストで再検証](./reports/severity-evaluation-20261225/README.md)しました。

主要指標と判定条件の計算に使う事実・仮定をたどり、スライド、文書、論点整理、想定問答の実ファイルで[転記漏れを検査](./docs/guide.md#calculation-inputs)します。[パン屋の案件での実モデル再検証](./reports/calculation-inputs-20261225/README.md)では、両ホストで作成した資料のコピーに加えた欠落128件と誤記48件をすべて検出しました。

### ホストにインストールする

クローンしたリポジトリのルートで、利用するホストのコマンドを実行します。

| ホスト | マーケットプレイス登録 | インストール |
|---|---|---|
| Claude Code | `claude plugin marketplace add "$PWD"` | `claude plugin install nexusmith@nexusmith` |
| Codex | `codex plugin marketplace add "$PWD"` | `codex plugin add nexusmith@nexusmith` |

`sh scripts/nexusmith setup` でプラグイン用の仮想環境を準備し、新しいセッションで「nexusmith の proposal で、架空のパン屋の注文システムを試算して」と依頼してください。[共通スキル](./skills/proposal/SKILL.md)から同じ CLI を呼び出します。

## 文書ガイド

| 文書 | 読みどころ |
|---|---|
| [専門家の回答をAIで判定する](./reports/ai-judging-20261230/implementation.md) | [判定コマンドの使い方](./docs/quality.md)、[調査](./reports/ai-judging-20261230/README.md)、架空6案件・新旧94組の[比較画面](./reports/ai-judging-20261230/compare.html)、計算違いと検討漏れを含む実モデル試験 |
| [判断条件の引き継ぎと11役の再評価](./reports/decision-handoff-20261231/README.md) | 新規44組で合格候補は18件から30件に、重大指摘のある回答は3件から6件に増加。旧案件の追試も踏まえ全11役の登録を保留し、[確認者向けに価格・権限・公開条件を明記](./docs/quality.md#指標の公表と投資案の検討を分ける) |
| [切替・停止の個別承認、投資案の検査と13役の再評価](./reports/decision-scoped-20261231/README.md) | 未使用の架空6案件の52組で合格候補が26件から41件に増加。編集担当C01と図解担当C04の[手順を案件ごとに選択](./docs/quality.md#案件で検証済みの判断手順を指定する)できる |
| [判断の前提・承認範囲・引用の検査と14役の再評価](./reports/decision-evidence-20261231/README.md) | 未使用の架空6案件で合格候補が20件から28件に増加。全社アーキテクチャ担当（I02）の手順を追加。[手元での根拠検査](./docs/quality.md#判断の前提と引用を手元で検査する) |
| [保留14役の再検証と旧案件の追試](./reports/decision-retest-20261231/README.md) | 第4版で架空6案件の56組と前回の22回答を別々に検証。重大指摘と項目別の低下が残り、この版の登録は保留 |
| [専門家16役の再検証と旧システム停止の判定手順](./reports/decision-followup-20261231/README.md) | 新しい架空6案件・64組を比較。IT資産管理とITガバナンスの2役で[案件ごとに手順を選択](./docs/quality.md#案件で検証済みの判断手順を指定する)できる |
| [移行判定と資料公開の助言を12役で比較](./reports/decision-briefs-20261230/dual.md) | CodexとClaudeで架空6案件・72組を比較。合格候補は18件から56件に増加。[改訂案の作成から再評価まで](./docs/specialist-regression.md#判断用の手順と自動作成した改訂案を試す)を自動化 |
| [専門家83役の評価・改善・再評価](./docs/specialist-regression.md) | PR・push時に保存済みの得点を比較。手元では弱点から手順を改訂し、元の案件と別案件で新旧を自動比較できます。[架空16案件・166回答の初回実測](./reports/specialist-matrix-20261230/README.md) |
| [専門家12役の改訂案と原典の照合](./reports/specialist-evidence-20261230/README.md) | 保存済み120回答を確認。架空の2案件で追試し、出典管理とアクセシビリティの手順を改訂 |
| [専門家3役の再検証と、繰越契約の判断訂正](./reports/specialist-recheck-20261229/README.md) | 根拠の読み違いが残った役の手順を改訂。モデル自身の誤判定を、同じ初回案から3条件で再検討 |
| [請求システムのAI試行と配布前検査](./reports/billing-pilot-20261229/README.md) | 専門家3役の新旧比較、見積訂正で提言が変わる条件、配布を保留した理由 |
| [GitHub・Boxの権限変更の模擬試験](./reports/provider-rehearsal-20261229/README.md) | 追加アカウントを使わずに、権限取消時の保留、再認可、見積訂正後の再制作を検証 |
| [17役の改訂と誤った判断の再検討](./reports/decision-recovery-20261229/README.md) | 架空の集荷案件で匿名採点を反復。配送契約6件で、判断の修正に追加助言が役立つか検証 |
| [83役の匿名評価と追加助言の検証](./reports/neutral-review-20261229/README.md) | 採点の揺れと8役の手順改訂、同じ初回案を使った5条件の比較、過去に年額を誤った回答の再検証 |
| [専門家の再評価と分野横断の提案検証](./reports/decision-review-20261228/README.md) | 10役の再評価とデータ分野3役の追加改訂、架空6案件での編成比較、見積で判定が変わる3案件と提案資料の検証 |
| [専門家の手順改訂と、判断条件に応じた追加確認](./reports/adaptive-review-20261228/README.md) | 改訂65役と据え置き18役の比較、基盤移行6案件での統括単独・固定編成・自律編成の検証 |
| [統括の再検討と専門家の助言を分けて測る](./reports/matched-review-20261228/README.md) | 同じ原典と初回回答を使った7案件の比較、専門家別の誤りの発見・修正、追加確認の予約、83役の再試験 |
| [追補資料と専門家の配置が判断に与える影響](./reports/specialist-routing-20261228/README.md) | 架空4案件を両ホストで比較。資料の範囲と助言役の人数を変えた結果、83役の回帰検査 |
| [専門家の助言と統括の判断](./reports/adviser-impact-20261228/README.md) | 7案件で助言の有無を比較。役別の採用状況と実行負担、初回の重複配置を減らす設定 |
| [複数領域にまたがる判断と実行負担の比較](./reports/cross-domain-20261228/README.md) | 返金・基盤移行・店頭端末の3案件で4編成を比較。原典を明確にした再試験と個別採点による回帰検査 |
| [専門家の誤判断と追加費用の検証](./reports/adaptive-20261228/README.md) | 再試行の課金・ROI の訂正、架空2案件での応用、分析中の増員と4編成の精度・費用 |
| [専門家28役の改訂と自動選定の検証](./reports/specialists-20261228/README.md) | 新旧回答の再採点、移行案件の5条件、単独・固定・自動選定の精度と費用 |
| [専門家83役の評価と編成の比較](./reports/evaluation-20261228/README.md) | 旧版8回答の個別再評価、全174回答のAI評価、架空3案件の精度・費用と[後続課題](https://github.com/wfukatsu/nexusmith/issues/131) |
| [商談資料からの提案と導入検証](./docs/implementation.md) | 調査、提言案、修正履歴、権限管理、配布前検査 |
| [PR #97 の受入検証と追加修正](./reports/acceptance-97-20261227/README.md) | 実ホストでの11役の引き継ぎ、3案の適否と根拠、現行35ページと比較21ページの再検査、残る利用条件 |
| [架空案件3件の検証結果と再現手順](./reports/fictional-portfolio-20261227/README.md) | 提言の変化、表示検査52ページ、模擬権限・費用と実績の区別、追加課題5件 |
| [基幹刷新案件の一連の検証](./docs/modernization-pilot.md) | 架空の原典から、費用訂正、移行の遅延、推奨案の変更、納品前の停止まで |
| [選定と5年計画](./docs/strategy.md) | 必須条件、同順位、意見の対立、技術上の制約、年度別の費用と要員 |
| [専門家の分析資料と契約照会](./docs/analysis-packs.md) | [データ戦略とAI](./docs/data-ai.md)、[FinOpsとリスク](./docs/infra-risk.md)、法務・知財の照会履歴 |
| [経営向けの図解と表示検査](./docs/visuals.md) | PowerPoint、Word、Excel、draw.io を描画して対象要素と対応付ける |
| [試作品と変更の追跡](./docs/media.md) | [経営ダッシュボードと業務画面](./docs/experience.md)、[説明用3Dと映像](./docs/scene-media.md)、訂正前後の照合 |
| [独立検証と引き渡し](./docs/assurance.md) | 別モデルと人による審査、読者別のファイル検査、承認の見直し |
| [利用区分別の導入手順](./docs/readiness.md) | 配布候補の検査、利用開始、復旧、終了、[専門家の評価と請求照合](./docs/quality.md) |
| [最終形に向けた36件の実装・検証状況](./reports/roadmap-20261227/README.md) | 2ホストの実モデル試行、媒体の差分、追加課題、利用区分別の保留理由 |
| [残る8課題の再検証](./reports/remaining-20261228/README.md) | 原典の再取得、削除記録、権限の監査、匿名採点と計時、商談集計、配布候補の検査と未確認事項 |
| [先行8件の検証と達成条件](./reports/controls-20261226/README.md) | 外部原本の一括照合、担当者交代時の保護、83役の評価、業務目標の判定、配布保留の根拠 |
| [外部資料の訂正・保管と専門家の二重採点](./reports/reassessment-20261225/README.md) | 4サービスの7版、保管先6か所、知識の承認手順、80役168回答の独立評価と人による確認対象 |
| [提案の受入確認と残課題の検証](./reports/verification-20261225/README.md) | 図を中心にした提案の確認、失効通知、暗号化、3役の再評価、MIT と依存物の再検査 |
| [N01〜N26 の実装と検証記録](./reports/implementation-20261225/README.md) | 架空案件と両ホストで確認した範囲、未検証の項目、ライセンスと名称の扱い |
| [残課題17件の実装と検証](./reports/acceptance-20261225/README.md) | 調査予算、移行計画、法務照会、83役の実モデル評価、互換性と配布前の確認事項 |
| [外部連携と配布前検査の再検証](./reports/integration-20261225/README.md) | Google Slides での訂正前後の実生成、外部原本の版管理、テンプレートの分離、Python 環境別の SBOM 照合 |
| [確認票、Office と権限の追加検証](./reports/followup-20261225/README.md) | 人による確認と採点の手順、PowerPoint 全27枚、変更通知、両ホストの権限試験、配布保留の根拠 |
| [旧版資料の利用制限と復旧試験](./reports/lifecycle-20261225/README.md) | 失効後の再利用防止、暗号化した案件の復元、導入中断からの復旧、採点と効果測定の検査結果 |
| [契約更新案の価格訂正と再選定](./reports/offer-ranking-20261225/README.md) | 最安案の逆転、同額、予算超過など7通りの検査結果と再承認の手順 |
| [架空の契約更新案件をレビューする](./docs/implementation.md#fictional-pilot) | モデルを呼び出さずに、追加調査から見積訂正、提案一式の検証、レビュー票の作成までを再現 |
| [利用ガイド](./docs/guide.md) | 実行例、案件入力、専門家の回答、訂正と検証、運用上の制限 |
| [コンセプト文書](./CONCEPT.md) | 解決したい課題、顧客提案の進め方、専門家と人の役割、開発ロードマップ |
| [基本設計書](./BASIC_DESIGN.md) | システムの全体構成、根拠台帳のデータモデル、変更の影響範囲、承認と案件分離 |
| [詳細設計書](./DETAILED_DESIGN.md) | 共通操作の入出力、計算と判定の手順、手編集の保護、障害復旧、受入試験 |
| [wfukatsu の開発史と nexusmith](./reports/wfukatsu%20の開発史と%20nexusmith.md) | 先行プロジェクトから得た設計上の教訓と、パン屋のネット注文を題材にした実証案 |
| [公開リポジトリ26件の一覧](./research_notes/wfukatsu%20の開発史と%20nexusmith/repositories.md) | 調査時点の各プロジェクトの取り組み、参照した版、調査方法と限界 |

## 最初の題材は、顧客向けの提案一式

商談メモや顧客の提供資料から問いを立て、現状維持を含む選択肢を比較します。ホストが提言と反証をまとめ、共通 CLI が台帳の計算、資料制作、読み戻しを担当します。数値は別プロセスで再検算し、引用の妥当性や図の意味は担当者が確認します。

### 保守費の訂正で、提言はどう変わるか

架空の案件で、顧客から年間保守費の訂正が届いたとします。5年間の予算上限は5.5億円です。

| 項目 | 訂正前 | 訂正後 |
|---|---:|---:|
| 年間保守費 | 1.2億円 | 1億円 |
| 5年間の保守費 | 6億円 | 5億円 |
| 予算上限との差 | 5,000万円超過 | 5,000万円の余裕 |

訂正後は「予算を超えるため、保守契約の見直しを優先する」という提言の理由が成立しません。別の理由で見直す必要があるか、現状維持も含めて再検討します。

資料では、試算表とスライドの該当箇所に更新案を示します。人が編集した想定問答は差分を確認するまで保留し、金額に依存しない構成図はそのまま残します。過去に人が下した決定は、当時の根拠とともに保持します。

[根拠台帳の記述例](./BASIC_DESIGN.md#model) · [訂正の承認と適用手順](./DETAILED_DESIGN.md#change) · [成果物の更新と検証](./DETAILED_DESIGN.md#media)

<a id="p0"></a>

## テストと設計レビューへの対応

上記の仮想環境で、[実ファイルを使う通し試験](./tests/test_workflow.py)、[専門家の並列実行と再開](./tests/test_parallel.py)、P0〜P2 の中核処理を試験できます。文書と交換仕様の検査は[別途実行](#verify)します。試験は模擬ホストを使い、外部サービスへの送信や認証情報の設定はありません。

```sh
.venv/bin/python -m unittest discover -s tests -v
```

### P0 の確認項目

| 課題 | 参照実装で確かめること | 設計と試験 |
|---|---|---|
| [#1](https://github.com/wfukatsu/nexusmith/issues/1) | 保守費を訂正すると5年分が5億円になり、過去の決定は6億円のまま残る | [依存先の改版](./DETAILED_DESIGN.md#evaluate) · [AT36](./tests/test_project.py) |
| [#2](https://github.com/wfukatsu/nexusmith/issues/2) | 訂正の採用前に関連資料を保留し、旧版維持でも再検証と再承認を求める | [原本の再確認](./DETAILED_DESIGN.md#source-hold) · [AT37](./tests/test_project.py) |
| [#3](https://github.com/wfukatsu/nexusmith/issues/3) | 通常の訂正に承認・検証記録の変更を混ぜると全件を拒否する | [書き込み経路](./DETAILED_DESIGN.md#write-rules) · [AT38](./tests/test_project.py) |
| [#4](https://github.com/wfukatsu/nexusmith/issues/4) | 2セッションが競合しても送信は1回に限り、結果不明なら再送を止める | [実行権と結果照合](./DETAILED_DESIGN.md#dispatch) · [AT39・40](./tests/test_delivery.py) |
| [#5](https://github.com/wfukatsu/nexusmith/issues/5) | 承認者資格・知識・法務回答・検証の独立性が失効したとき、影響先と理由を示す | [有効性の判定](./DETAILED_DESIGN.md#validity) · [AT41・42](./tests/test_project.py) |

[台帳](./nexusmith/ledger.py)と[案件管理](./nexusmith/project.py)は架空データをメモリ上で扱います。[外部操作](./nexusmith/delivery.py)は一時 SQLite と模擬接続先で検証します。実際の本人認証、原本の取得、Office ファイルの編集、複数ホストからの実行は[検証範囲](./DETAILED_DESIGN.md#p0-tests)に含みません。

<a id="p1"></a>

### P1 の確認項目

| 課題 | 設計と確認内容 | 試験 |
|---|---|---|
| [#6](https://github.com/wfukatsu/nexusmith/issues/6) | [目的と成果物に合わせた専門家の選定、必須役の未提出による停止](./DETAILED_DESIGN.md#staffing) | [AT48](./tests/test_advisory.py) |
| [#7](https://github.com/wfukatsu/nexusmith/issues/7) | [経営・営業・財務・データ戦略・AI・セキュリティ・法務の分析評価](./DETAILED_DESIGN.md#assessment) | [AT51](./tests/test_advisory.py) |
| [#8](https://github.com/wfukatsu/nexusmith/issues/8) | [反証の重大度と制作に進むための再検証](./DETAILED_DESIGN.md#rebuttal) | [AT49](./tests/test_advisory.py) |
| [#9](https://github.com/wfukatsu/nexusmith/issues/9) | [提言から元の問い、棄却した仮説、施策と測定方法を追跡](./DETAILED_DESIGN.md#decision-chain) | [AT52](./tests/test_advisory.py) |
| [#10](https://github.com/wfukatsu/nexusmith/issues/10) | [契約版・条項別に法務の回答と付帯条件を確認](./DETAILED_DESIGN.md#legal-review) | [AT47](./tests/test_sources.py) |
| [#11](https://github.com/wfukatsu/nexusmith/issues/11) | [初回制作、既存資料の取り込み、手編集を保持した統合](./DETAILED_DESIGN.md#artifact-lifecycle) | [AT43・44](./tests/test_artifacts.py) |
| [#12](https://github.com/wfukatsu/nexusmith/issues/12) | [同じ原本 ID を持つ別アカウント・サービスを識別](./DETAILED_DESIGN.md#source-key) | [AT45](./tests/test_sources.py) |
| [#13](https://github.com/wfukatsu/nexusmith/issues/13) | [案件とワークフローの同時予約、費用不明時の保留と精算](./DETAILED_DESIGN.md#budget) | [AT46](./tests/test_runtime.py) |
| [#14](https://github.com/wfukatsu/nexusmith/issues/14) | [承認範囲と影響の共通表示、古い表示への応答を拒否](./DETAILED_DESIGN.md#confirmation) | [AT53](./tests/test_artifacts.py) |
| [#15](https://github.com/wfukatsu/nexusmith/issues/15) | [権限取消・訂正・手編集・中断・移行を組み合わせた復旧](./DETAILED_DESIGN.md#combined) | [AT50](./tests/test_runtime.py) |

[専門家と提言](./nexusmith/advisory.py)は構造化した入力、[原本と法務](./nexusmith/sources.py)は架空の契約と回答、[制作と承認](./nexusmith/artifacts.py)は編集可能な JSON と共通テキスト表示を使います。[予算と復旧](./nexusmith/runtime.py)は SQLite の独立した接続で競合を再現します。AT50 は[手編集と承認待ち](./tests/test_artifacts.py)および[同額の訂正](./tests/test_sources.py)も含みます。実際のホスト画面と Office 形式の検証は今後行います。

<a id="p2"></a>

### P2 の確認項目

| 課題 | 設計と確認内容 | 試験 |
|---|---|---|
| [#16](https://github.com/wfukatsu/nexusmith/issues/16) | [処理別のモデル比較](./DETAILED_DESIGN.md#model-evaluation) | [AT54](./tests/test_comparison.py) |
| [#17](https://github.com/wfukatsu/nexusmith/issues/17) | [配布前検査](./DETAILED_DESIGN.md#release-check) | [AT55](./tests/test_release.py) |
| [#18](https://github.com/wfukatsu/nexusmith/issues/18) | [共通知識の発行](./DETAILED_DESIGN.md#reuse) | [AT56](./tests/test_knowledge.py) |
| [#19](https://github.com/wfukatsu/nexusmith/issues/19) | [編成と導入効果](./DETAILED_DESIGN.md#outcomes) | [AT57](./tests/test_comparison.py) |
| [#20](https://github.com/wfukatsu/nexusmith/issues/20) | [交換仕様の整合性](./DETAILED_DESIGN.md#contract-check) | [AT58](./checks/test_contracts.py) |

[比較と集計](./nexusmith/comparison.py)では、架空の計測値で手法の選定と商談化率を検算します。[知識共有](./nexusmith/knowledge.py)では、審査と承認を終えた手順だけを許可範囲で公開します。[配布検査](./nexusmith/release.py)は `candidate` で実際のプラグイン ZIP と依存関係の一覧、SBOM、保留理由を保存します。社外への配布は行いません。

<a id="verify"></a>

### 文書と交換仕様を検査する

隔離した環境に検査用の依存物を導入し、共通操作20件とコンセプト・両設計書の JSON / YAML 例を検査します。依存物の導入時はパッケージの取得が必要です。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r checks/requirements.txt
.venv/bin/python -m checks
.venv/bin/python -m unittest discover -s checks -v
```

[操作の型](./nexusmith/contracts.py)や[生成規則](./nexusmith/exchange.py)を変更した場合は、`.venv/bin/python -m checks --write-schema` で [JSON Schema](./schemas/exchange-1.0.schema.json) を再生成し、差分を確認します。[GitHub Actions](./.github/workflows/verify.yml) でも Python 3.11 と 3.14 でインストール後の CLI、中核処理、交換仕様を検査します。

## 開発計画と課題

設計書には組織の認証基盤、遠隔連携、効果測定を含む目標仕様も記載しています。実装した範囲と利用条件は[利用ガイド](./docs/guide.md#limits)を参照してください。

- [ロードマップ](./CONCEPT.md#roadmap)で各段階の目標と達成基準を確認できます。
- [受入試験](./DETAILED_DESIGN.md#tests)に、試験用の入力と期待する結果をまとめています。
- [設計レビューの課題一覧](https://github.com/wfukatsu/nexusmith/issues?q=is%3Aissue%20label%3Adesign-review)で、優先度ごとの対応方針と受入条件を追跡できます。
