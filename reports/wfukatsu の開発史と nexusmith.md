# wfukatsu の開発史と nexusmith

2026年12月24日調査 ｜ [Wataru Fukatsu / Scalar 共同創業者・CEO](https://github.com/wfukatsu) ｜ [公開リポジトリ全26件の一覧と調査方法](../research_notes/wfukatsu%20の開発史と%20nexusmith/repositories.md)

公開履歴で一貫しているのは、**専門家がどの資料を読み、何を判断し、どう確かめて人に渡すかを、繰り返し使える手順にすること**だ。2025年には既存システムを読み解いて移行計画を作り、2026年には顧客の商談記録から次の訪問で使う資料を作るところまで広がった。大手町の風の解析では、一つの計算を数値、報告書、3D モデルを使った映像で説明している。

nexusmith の直接の前身として、設計・検証を扱う **nexus-architect** と、商談分析・提案制作を扱う **slide-forge** の両方が重要だ。特に後者には、出典、計算式、対案、判断を変える条件を記録する仕組みがすでにある。次の課題は、前提が変わったとき、計算結果と一緒に**提言の理由まで見直せるようにすること**だ。

## 1. 取り組みの変遷

### 2025年6〜8月　分散システムを動く例で説明する

公開リポジトリで最も古い [microservices-example](https://github.com/wfukatsu/microservices-example) は、注文や在庫など、業務上の関係がわかる題材で ScalarDB と Spring Boot の使い方を示した。本人名義の変更には[予約確定と在庫チェック](https://github.com/wfukatsu/microservices-example/commit/3d0c65a65ee00feedf40bd8aeacd97a6ad15f926)、[配送追跡情報の取得と単体テスト](https://github.com/wfukatsu/microservices-example/commit/fc430fdd760cbbc1929b43ce12c8781ea7bc40a8)がある。

### 2025年11月〜2026年2月　システムを診断し、改善案を作る手順を残す

[Prompt-Templates の実行例](https://github.com/wfukatsu/Prompt-Templates/blob/a4477bfb197486c758982b16efbcda51597e4719/system-design/sample/README.md)では、改ざん検知機能を持つファイルシステムの設計書とコードを Gemini CLI で分析した。結果はドメイン分析、現状の構造、目標設計、移行計画、運用、モジュール性の評価と改善計画など8本の報告書に分かれている。**一つの調査から、役割の違う複数の成果物を作る**という発想がすでに見える。

12月の [refactoring-agent-for-claude-code](https://github.com/wfukatsu/refactoring-agent-for-claude-code) では手順を Claude Code で実行できるようにし、[報告書の HTML 統合](https://github.com/wfukatsu/refactoring-agent-for-claude-code/commit/cbc67a00a03c505c3e7425ffd9f64c79d31ab9c6)や翌年1月の[構成見積もり](https://github.com/wfukatsu/refactoring-agent-for-claude-code/commit/9b7f8cdadfa20761a1beec3b44b4c3e6fa029064)を追加した。2月には [architecture-redesign-agent で評価式を明文化](https://github.com/wfukatsu/architecture-redesign-agent/commit/93ee091af1df1de8fbc5bacab7f05d4d6aa60102)し、[coding-agent-for-scalardb](https://github.com/wfukatsu/coding-agent-for-scalardb) では4段階・13ステップの実装計画に5観点のレビューと工程横断の整合性確認を組み込んだ。

### 2026年3〜8月　設計の手順を統合し、実装で試す

3月23日の [nexus-architect 初回コミット](https://github.com/wfukatsu/nexus-architect/commit/039862aa3cbf993b543cfa7fbc44a889c07946ca)は、上の3プロジェクトから設計手法を取り込んだと明記している。当初は8分類・24スキルで、工程間の依存関係、並行レビュー、ScalarDB を使わない経路を含んでいた。[12月24日の構成](https://github.com/wfukatsu/nexus-architect/blob/9e291fe02ea8db681beb60effe02b8122369404c/README.md)では、Claude Code 向けに5プラグイン・144スキルを備え、Codex と Omnigent でも同じスキルを使う。

8月の [api-impl](https://github.com/wfukatsu/api-impl) は、2025年と同じ注文業務に戻った好例だ。今回は要件、設計、6観点のレビュー、実装仕様、コード生成、検証を nexus-architect で進めたと記録している。在庫引当には強い整合性を保つ 2PC、決済から出荷には補償処理を伴う Saga、カートの仮予約には TCC を使い、業務ごとの設計判断を比較できる。

### 2026年4〜10月　原資料を読み取り、再利用し、編集できる形にする

この時期には、システム設計と並行して、情報の受け渡しを扱うツールが増えた。

| 工程 | 具体的な取り組み |
|---|---|
| 原資料を保つ | [obsidian-wiki](https://github.com/wfukatsu/obsidian-wiki) は原資料と生成した解説を分け、矛盾やリンク切れを点検する。[lorebook-chunker](https://github.com/wfukatsu/lorebook-chunker) は同じ入力から同じ文書断片の ID を再現する。 |
| 参照する版を決める | [OKF-ScalarDB-ScalarDL](https://github.com/wfukatsu/OKF-ScalarDB-ScalarDL) は製品とバージョンごとに情報を分け、参照元のコミットを記録する。 |
| 読み取れない箇所を残す | [ocr-lib](https://github.com/wfukatsu/ocr-lib) は取り消し線、チェック欄、帳票の項目と値の関係を扱い、不確実な箇所を人が確認する一覧にする。 |
| 編集と修正を支える | [report-studio](https://github.com/wfukatsu/report-studio) は見積書や請求書にデータを差し込み、テンプレートの版を管理する。AI が提案した変更を差分で確認して取り消せる。 |
| 作業を測る | [claude-code-recorder](https://github.com/wfukatsu/claude-code-recorder) はツール利用、時間、トークン、費用を記録する。人の準備・手直し時間は別に測る必要がある。 |

### 2026年8〜12月　顧客の課題から提案と判断材料を組み立てる

**nexusmith の最初の題材「顧客向けの提案一式」に最も近いのは slide-forge だ。** コミットをたどると、図を正しく描くことから、営業が何を確認し、顧客に何を提案するかへと対象が広がった。

| 日付 | slide-forge で加わった機能 |
|---|---|
| 8月1日 | [図解主体のスライドを生成](https://github.com/wfukatsu/slide-forge/commit/c8bee8f04b4776ee5a36fe3e1013ab6d971efc4e)。はみ出し、重なり、矢印の接続漏れを生成前に調べる。 |
| 8月5日 | [ヒアリングから提案構成の承認まで](https://github.com/wfukatsu/slide-forge/commit/2d54cb1a02e963b4a627802102db5f84a4c1444f)を定義し、[構成図と構成内訳](https://github.com/wfukatsu/slide-forge/commit/8a33b9c54f1859501642ae22e0245e1e4a923762)を組み込む。 |
| 8月11日 | [顧客別の営業活動台帳](https://github.com/wfukatsu/slide-forge/commit/92660f11bc5e28ea47cc13db1f3f7f31fc576430)を導入。証拠のない「確認済み」を拒み、未回答の論点を次に誰に何を聞くかに変える。 |
| 8月22日 | [一つの質問票を Markdown・Excel・Google スプレッドシートへ展開](https://github.com/wfukatsu/slide-forge/commit/a2b017e84f6944246f3e7f6db6661717e52b138a)。質問 ID を使って回答を読み戻す。 |
| 10月3日 | [試算表とスライドを連携](https://github.com/wfukatsu/slide-forge/commit/a561508c571917ca4b4bd09e15566614a2cc7179)。連携した数値とグラフを更新し、[手で編集された箇所は上書きせず報告](https://github.com/wfukatsu/slide-forge/blob/82eb7a135f876f31f089fc40386d267731b70aed/scripts/sync_deck.py)する。 |
| 12月10日 | [出典・主張・計算式・提言の点検](https://github.com/wfukatsu/slide-forge/commit/80d004e45b69fadcdb082fab7ec88a1e6c57f15d)を追加。対案、提言が成立しなくなる条件、通常時と悪化時の試算を記録できる。 |

[営業活動台帳](https://github.com/wfukatsu/slide-forge/blob/82eb7a135f876f31f089fc40386d267731b70aed/scripts/scalar/account_ledger.py)は顧客との活動を、[資料の出典情報](https://github.com/wfukatsu/slide-forge/blob/82eb7a135f876f31f089fc40386d267731b70aed/references/evidence.md)は個々の数値や主張を管理する。後者は資料ごとに有効化する仕組みだ。nexusmith では、この二つを案件単位でどう結び、提案書・試算表・図・想定問答のどこに影響するかを追えるようにするかが設計の焦点になる。

### 2026年10〜12月　知財、財務、物理現象へ広げる

- **知財**　[patent-draft](https://github.com/wfukatsu/patent-draft) は設計書から発明候補を抽出し、出願草案と編集可能な図面を作る。本文と図面の符号、引用根拠を照合する。文章と図が同じ内容を表すか確かめる先例だ。
- **財務**　[stockval](https://github.com/wfukatsu/stockval) は企業の開示情報を収集し、財務分析と DCF 試算、対話に利用する。公開範囲は文書と macOS 用バイナリで、内部の計算実装は今回確認していない。
- **3D・映像**　2月の [claude-skills](https://github.com/wfukatsu/claude-skills) ですでに物理シミュレーションを扱っている。12月の [3d-phys-simulation](https://github.com/wfukatsu/3d-phys-simulation) では、大手町・丸の内の建物2,654棟を使って台風相当の風を計算し、[条件と限界を記した報告書](https://github.com/wfukatsu/3d-phys-simulation/blob/bc13894deab8bdde59f1750a7f204854c929280d/runs/otemachi-typhoon/out/report.md)、数値データ、3D モデル、66秒の動画を公開した。想定条件に基づくシミュレーションである。
- **現場での判断**　[metal-scanner-poc](https://github.com/wfukatsu/metal-scanner-poc) はスマートフォンで金属の材質・残量・再利用可能性を一次推定する。品質保証や安全上重要な判断への利用を明示的に除外している。

## 2. 実際の失敗から残せる設計上の教訓

nexus-architect の履歴には、nexusmith の設計判断に使える具体的な記録がある。

| 起きたこと | nexusmith での活かし方（提案） |
|---|---|
| 要件を別々に採番した結果、異なる要件に同じ ID が6件発生した。[8月の修正](https://github.com/wfukatsu/nexus-architect/commit/4cbac8d46ff6acc2bb1f18fa1a604c2b464966e0) | 根拠 ID は案件の台帳で一元管理する。並行作業の統合時に重複と参照切れを検査する。 |
| 約4 MB の統合報告書を各担当に読ませる運用が成立せず、網羅性やスコアなど5観点の測定をコードに移した。[11月の変更](https://github.com/wfukatsu/nexus-architect/commit/9e206cb6afb3d5a7af180e092e4e017e7893487d) | 数式・単位・引用先・図中の参照はコードで確認する。独立した検証担当は、説明が根拠を超えていないかを読む。 |
| ある実行で96分中約22分が助言待ちだった。相談回数を抑えた時点で、改善効果は未計測だった。[12月の変更記録](https://github.com/wfukatsu/nexus-architect/commit/1ce86eafc5cb7fdee6900f02b745760a1cb50078) | 同一案件で統括のみの場合と専門家を加えた場合を比較する。所要時間、費用、重大な見落とし、人の修正時間を分けて測る。 |

## 3. 公開サンプルで確かめられる次の課題

[slide-forge の架空のパン屋チェーンの提案例](https://github.com/wfukatsu/slide-forge/blob/82eb7a135f876f31f089fc40386d267731b70aed/examples/evidence-demo.json#L93-L220)には、ネット注文を1日25件受けた場合の回収期間が約21.6か月とある。一方、同じファイルで25件を判断基準にした理由には、回収が2年を超えると書かれている。この差は、前提を固定すれば検算できる。

初期費用900万円、平均客単価1,850円、年間360日営業、限界利益率30%を使い、公開例の式 `回収月数 = 9,000,000 ÷ (1日の注文数 × 1,850 × 360 × 0.30) × 12` で再計算した。

| 1日の注文数 | 回収期間 | 24か月以内か |
|---:|---:|---|
| 40件 | 13.5か月 | はい |
| 25件 | 21.6か月 | はい |
| 23件 | 23.5か月 | はい |
| 22件 | 24.6か月 | いいえ |

**24か月の境界は1日約22.52件。** 整数でみると23件で条件を満たす。25件を余裕のある運用基準にすることはできる。その場合は、計算から導いた境界と、経営判断で上乗せした余裕を区別して記録する必要がある。これは公開サンプル内の説明についての指摘で、顧客案件での誤りを示すものではない。

### 最初の実証案

顧客データなしで、この例を使って根拠台帳を試せる。まず「25件で2年を超える」という記述に警告を出せるか確かめる。次に仮の変更として、限界利益率を30%から25%に下げる。1日25件での回収期間は約25.9か月に延び、24か月の条件を外れる。

このとき、**試算表、提案スライド、想定問答の結論を更新するか、要再確認として示す**。一方、注文方法の構成図など、利益率と無関係な箇所は維持する。これができれば、冒頭の構想にある「影響箇所だけ更新」を、既存資産を使って検証できる。その後に使用許諾を確認した過去案件で、準備時間と修正漏れを測る。

---

**調査範囲**　[GitHub プロフィール](https://github.com/wfukatsu)と本人所有の公開26件について、README、スキル定義、実装、サンプル、コミット履歴を照合した。日付は日本時間。公開履歴の最初の事例を職歴の開始時期とはみなしていない。各ツールの性能、社内定着、商談への効果は未検証。nexusmith への接続と実証案は、共有されたコンセプトに基づく今回の考察である。
