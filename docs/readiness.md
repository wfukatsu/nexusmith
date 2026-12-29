# 利用区分ごとの条件と導入手順

社内導入と顧客企業での限定試用に先立ち、配布候補をどの範囲で使えるかを確認する手順です。初めて使う担当者と、利用を承認する責任者を対象にしています。

現時点で使えるのは**個人の架空案件だけ**です。社内の実案件と顧客環境での試用は、配布前検査の保留と未確定の承認が残っているため使えません。保留が残っていても、架空案件の手順は最後まで試せます。

実データの利用、組織認証への接続、顧客への配布、外部公開は、この手順では行いません。

## 検証結果をどこまで使えるか

個人利用版の完了（#63）と、その後の継続課題（#131）は別々に判定します。次の表は各判断に使う記録と、保留を解除できる条件を示します。

| 判断 | 確認済みの範囲 | 次に必要な記録 |
|---|---|---|
| 個人の架空案件を試せるか | 配布候補がソースに一致し、`fictional` が `allowed` なら、下記の個人利用手順を実施できる | 版が変わるたびに候補と利用区分を再検査する |
| 専門家の改訂で回答が悪化しなかったか（#43） | 架空案件の匿名採点で要確認箇所を絞れる | 同じ役、ホスト、案件の新旧両方に人の個別採点が必要。[観点別の比較方法](quality.md#回答の引用を検査し個別採点の進み具合を確認する)に従い、未比較の組を残す |
| 正式配布できるか（#46・#50） | MIT表示と候補の一致を確認できる | 第三者の権利、名称の混同リスク、全依存物、対応環境、監査と復旧を対象版ごとに確認し、保留の解消を検査する |
| 社内案件を扱えるか（#29・#39・#40） | 架空の原典と模擬権限で、利用を止めて再開する工程を検査できる | 実際の原典の再認可、組織の鍵・権限・監査、複製の保持と復旧を実証し、`internal` の承認を確認する |
| 顧客環境で試用できるか | 社内案件の承認を流用しない | 顧客ごとの情報範囲、合意、責任者、期間、終了時の削除を確認し、`customer_trial` を判定する |
| 導入効果や実費を報告できるか（#47・#135） | 架空案件で集計式を検証し、起動回数とトークン使用量を記録できる | 実案件3件以上の実測と前年同期の記録、両期間終了から各90日の観察、試行に対応する請求明細を、それぞれの報告に用いる |

回答の評価、導入効果、請求額はそれぞれ独立した検証項目です。個人利用に組織契約を求める条件や、`readiness` が自動的に承認する項目には含めません。模擬試験に合格しても、実データの利用や社外提供の許可は得られません。

## インストール直後の確認

セットアップ後に `sh scripts/nexusmith doctor` を実行します。通常の Python 環境でインストールした場合は `nexusmith doctor` も利用できます。案件やアカウントにはアクセスしません。

| 確認したい機能 | コマンド |
|---|---|
| 基本環境、導入済みの版と依存関係、役数 | `nexusmith doctor` |
| 資料の描画検査、動画 | `nexusmith doctor --require visual-qa --require film` |
| ホストの実行ファイル | `nexusmith doctor --require codex --require claude` |

`missing_tools` は任意機能も含む一覧です。指定した機能に必要なツールがなければ `required_but_missing` と `needs_input` を返します。確認対象は起動済みの CLI が読めるパッケージ情報と実行ファイルの有無です。起動できない場合はセットアップを再確認してください。認証、フォント、描画の成功や配布可否は別途確認します。

`pillow.in_reviewed_range` はリポジトリで確認済みの勧告範囲との照合です。オンライン監視や全依存物の検査は行いません。`status` が `ok` でも `distribution` は `held` のままです。配布検査の `checks.release_scan` はプラグインと wheel の本体と MIT 表示に加え、版、対象 Python、依存条件、CLI の起動先も照合します。

## 個人利用版の完了条件

ここでいう個人利用版は、同じプラグインの `fictional` 区分です。本人だけが読めるローカル領域で架空案件を扱います。組織用の保管庫や認証基盤は不要です。個人の端末であっても、社内情報や顧客資料を入れる場合は対象外です。

| 確認すること | 個人の架空案件で合格とする条件 | 実運用に移る前に必要な証跡 |
|---|---|---|
| 原典の利用権限（#29） | 模擬の変更・中断・失効で関連操作を止め、再取得と再認可後だけ復旧する。重複取込と別案件の混入は0件 | 実際に使うサービスで、所有者と異なる試験利用者の権限取消・再付与、同一版の再取得、操作記録を照合する |
| 保存と削除（#39） | 隔離した試験領域で鍵の失効による拒否、復旧、原本・履歴・一時領域・ログ・書き出し・バックアップの残存を検査する | 組織の鍵管理者による操作と監査記録を照合し、他端末・外部ホスト・事業者の複製と削除範囲を確認する。空のディレクトリだけで物理消去を認定しない |
| 本人と権限（#40） | 署名済みの模擬権限で担当交代、期限切れ、取消、自己承認の拒否を検査し、判定と監査記録が一致する | 組織の認証・権限発行元に接続し、両ホストで異動・退職・失効を反映する。監査記録の継続収集を証明する |

上記の模擬試験は実装の確認用です。個人利用者が外部サービスに接続したり、実際の利用者の権限を変更したりする必要はありません。試験専用の鍵や権限を使った検証に成功しても、組織の利用区分は変わりません。

個人利用版では、以下も同じ版で確認します。

1. 配布候補とソースが一致し、`readiness` が `tiers.fictional.use = allowed` を返す。配布・社内利用・顧客試用の保留をそのまま表示する。
2. 案件を作成し、原典訂正から承認待ち、再制作、検証、再開、復旧まで通す。架空の承認は実際の納品承認に数えない。
3. 同じ台帳の経営・技術資料、試算、図、試作画面、3D、動画で変更対象と維持対象が正解表に一致する。重大な未解決事項があれば納品を止める。
4. [専門家の採点と料金](quality.md)を集計し、一括指定と個別評価、試算と実費、架空の業務指標と実績を区別する。

`readiness` が確認するのは候補の一致と利用区分です。個別の案件の正解表や採点の内容は、別途テストと確認記録で検証します。

## 利用区分

| | 個人の架空案件 `fictional` | 社内の許可済み案件 `internal` | 顧客環境での限定試用 `customer_trial` |
|---|---|---|---|
| 使える機能 | モデルを起動しない操作。案件の作成、訂正、再制作、検証、検算、納品候補、再開、履歴、`parallel --dry-run`、`retention-audit`、`candidate`、`readiness` | 左に加え、暗号化と署名済み権限（`run --sealed`、`run --authority`、`access-check`）、原本の取り込みと書き出し（`ingest`、`extract`、`export`、`source-check`）、モデルを起動する `discover`、`parallel`、`benchmark` | 社内案件と同じ。顧客と合意した環境、参加者、期間の中に限る |
| 扱える情報 | 架空の情報、公開情報 | 架空、公開、社内情報。機密情報は `confidential_use` の承認がある場合だけ | 架空、公開、その顧客が試用のために提供した情報。当社の社内情報は持ち込まない |
| 扱えない情報 | 実在の顧客、社員、社内の情報 | 顧客から預かった情報、個人情報 | 個人情報、他の顧客の情報 |
| 責任者 | 試す本人 | 承認した部門が指名する案件責任者 | 指名された試用責任者と、顧客側の担当者 |
| 必要な承認 | なし | 責任者 `owner`、情報区分 `information_classes`、モデルの接続先 `model_destination`、保持と削除 `retention` | 社内案件の4件に加え、顧客との合意 `customer_agreement`、試用範囲 `trial_scope` |
| 保持と削除 | 本人だけが読めるローカルの場所に置き、試し終えたら削除 | 承認された期限まで。`retention-audit` で棚卸し、削除、再確認 | 顧客と合意した条件に従う。試用終了時に削除し、再確認の結果を顧客に報告 |
| 相談先 | プラグインの保守担当 | 案件責任者。解決しなければ情報セキュリティ担当 | 試用責任者と顧客側の担当者。解決しなければ情報セキュリティ担当と法務担当 |

個人情報はどの区分でも扱えません。架空案件でモデルを起動したい場合も、接続先の承認が必要なので社内案件の条件に従います。

### 中止条件

該当したら作業を止め、相談先に連絡します。自分の判断で再開しないでください。

| 区分 | 中止条件 |
|---|---|
| 架空案件 | 実在の顧客・社員・社内の情報を入力しそうになった。組織へのサインイン、コネクタ、外部の送信先を求められた。配布候補が元のソースと一致しなくなった |
| 社内案件 | 配布前検査の保留が再び現れた。承認が再確認期限を過ぎた。承認された区分にない情報が案件に入っていた。権限の取消、責任者の交代、モデルの接続先の変更があった。漏えいの疑い、宛先の誤り、説明のつかないファイルがあった |
| 顧客試用 | 社内案件の中止条件すべて。顧客が試用を取り下げた。合意した期間、参加者、環境が変わった。資料が合意した環境の外に出そうになった |

## 配布候補の可否を確認する

配布候補を作り、その候補について区分ごとの可否を表示します。リポジトリのルートで実行します。

```sh
work=$(mktemp -d)
nexusmith candidate . --out "$work/candidate"
nexusmith readiness . "$work/candidate"
```

`readiness` は候補を現在のソースから作り直して1バイトずつ照合し、一致しなければ `CANDIDATE_MISMATCH` で止まります。その後、配布前検査と同じ判定を当日の日付で再実行します。検査を緩める指定はありません。このコマンドは何も承認せず、何も送信しません。

互換性と検査の証跡がある場合は、候補の作成時と同じファイルを両方のコマンドに渡します。

```sh
nexusmith candidate . --out "$work/candidate" --evidence evidence/evidence.json
nexusmith readiness . "$work/candidate" --evidence evidence/evidence.json
```

### 結果の読み方

| 項目 | 内容 |
|---|---|
| `tiers.<区分>.use` | `allowed` なら利用可、`held` なら保留 |
| `tiers.<区分>.holds` | 保留の理由。`area` が証跡の種類、`reason` が内容 |
| `tiers.<区分>.carried` | その区分を止めないが、解決していない保留。架空案件が `allowed` でも配布の保留はここに残ります |
| `tiers.<区分>.decisions` | 承認事項ごとの状態 |
| `evidence.<種類>` | 証跡の種類ごとの `status`（`shown` または `held`）、保留理由、根拠ファイルと SHA-256 |
| `distribution` | 配布の状態。現在は常に `held` |
| `synthetic` | 証跡が架空なら `true`、組織の証跡なら `false`、追加の証跡がなければ `null` |

架空案件を止めるのは、候補そのものの不一致と、架空・公開以外の情報の利用だけです。社内案件と顧客試用は、どの種類の保留が1件残っていても `held` になります。

### 証跡の種類と保留理由

| 種類 `area` | 根拠 | 主な保留理由 |
|---|---|---|
| `candidate` 候補の同一性 | `plugin.zip`、`verification.json` | `unverified build`、`unexpected files`。顧客試用では `distribution held` |
| `content` 同梱物の検査 | 検査結果のファイル | `content_clean`。秘密情報や案件データが含まれないことの確認がない |
| `dependencies_rights` 依存物と権利 | `inventory.json`、`sbom.cdx.json` | `incomplete inventory`、`licenses_ok`、`origin_verified`、`third-party rights and name review pending` |
| `vulnerabilities` 脆弱性 | 検査結果のファイル | `unresolved: <識別子>`、`missing or unrelated scan`、Python ごとの検査漏れ |
| `compatibility` 互換性 | 実行記録の `proof` | `incomplete compatibility matrix`。両ホスト、各 Python、旧案件ごとに導入、更新、復旧、切り戻しの4件が必要 |
| `access_audit` 権限と監査 | `rollout.records` の記録 | `no record for this candidate`、`record for a different candidate`、`recorded check did not pass`、`record file missing or changed` |
| `recovery` 復旧手順 | 実行記録と `rollout.records` の記録 | `recovery and rollback not shown on every host and earlier case`、記録の不備は上と同じ |

未解決の脆弱性は、検査結果に記載がなくても、導入されている依存物の版から判定します。Pillow の [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) は、該当する版が入っている限り `unresolved` として残ります。分類できない保留理由は `vulnerabilities` に入り、社内案件と顧客試用を止めます。

## 承認と利用予定を記録する

承認、権限・復旧の記録、利用予定は、証跡ファイルの `rollout` に書きます。この部分は候補を作り直さずに更新できます。

```json
{
  "rollout": {
    "synthetic": true,
    "records": [
      {
        "area": "access_audit",
        "candidate": "<plugin.zip の SHA-256>",
        "passed": true,
        "file": "access.json",
        "file_sha256": "<access.json の SHA-256>"
      }
    ],
    "decisions": [
      {
        "tier": "internal",
        "topic": "owner",
        "state": "pending",
        "approver": "",
        "reference": "",
        "recheck": "",
        "candidate": ""
      }
    ],
    "uses": [
      {"tier": "internal", "information": ["internal"]}
    ]
  }
}
```

| 項目 | 書き方 |
|---|---|
| `synthetic` | 必須。試験用に作った証跡は `true`。`true` の間、社内案件と顧客試用は保留のまま |
| `records` | `area` は `access_audit` または `recovery`。`file` は証跡ファイルと同じフォルダーにある記録。1件でも不合格、別の候補向け、内容の変更があれば保留 |
| `decisions` | `tier` と `topic` の組ごとに1件。`state` は `approved`、`pending`、`rejected`。同じ組が2件あると保留 |
| `uses` | 区分ごとに扱う予定の情報。`fictional`、`public`、`internal`、`confidential`、`customer`、`personal` から選ぶ |

`approved` が有効になるのは、承認者 `approver`、承認記録の参照先 `reference`、候補の SHA-256、当日より後の再確認日 `recheck` がそろっている場合だけです。別の候補への承認や期限切れの承認は数えません。承認者の名前は結果に出力しません。

区分で認められていない情報を `uses` に書くと、`unapproved use of confidential information` のように保留理由として表示します。機密情報を扱う予定があるなら、先に `confidential_use` の承認を記録してください。

形式が正しくない場合は `INVALID_ROLLOUT_EVIDENCE` で止まります。読めない項目を無視して続けることはありません。

### 未確定の判断

次の判断は決まっていません。決まるまで、社内案件と顧客試用は保留のままです。

- 各区分の責任者と相談先の具体的な担当者
- 社内案件で扱える情報区分と、機密情報を扱うかどうか
- 利用を認めるモデルの接続先
- 保持期限と削除の確認方法
- 顧客との合意内容と、試用の環境・参加者・期間
- 第三者の権利と名称の確認、Pillow の勧告への対応

## 架空案件を最初から最後まで試す

初めて使う担当者は、隔離した場所で次の8段階を順に試します。入力は同梱の架空案件だけを使います。`confirm` は端末で本人が差分を読み、表示された文字列を入力する操作です。

### 1. 両ホストに導入する

配布候補を展開し、展開先で専用の環境を用意します。初回の `setup` は依存物を取得するためネットワークに接続します。

```sh
unzip -q "$work/candidate/plugin.zip" -d "$work/plugin"
cd "$work/plugin"
export XDG_CACHE_HOME="$work/cache"
sh scripts/nexusmith setup
```

ホストへの登録は [README の表](../README.md)のコマンドを使い、Claude Code と Codex のどちらでも同じ CLI が呼ばれることを確かめます。以下の `nexusmith` は、展開先では `sh scripts/nexusmith` に読み替えます。

### 2. 接続範囲を確認する

架空案件では組織の権限も鍵も使いません。次の2つが空であることを確かめます。

```sh
echo "${NEXUSMITH_AUTHORITY:-}" "${NEXUSMITH_KEY_REF:-}"
```

### 3. 初回の提案を作る

```sh
store="$work/store"
mkdir -m 700 "$store"
case_dir="$store/maintenance"
nexusmith demo --out "$case_dir"
nexusmith parallel "$case_dir" --host codex --dry-run
nexusmith parallel "$case_dir" --host claude --dry-run
```

`--dry-run` は担当と順序を表示するだけで、`started` は 0 です。`--dry-run` を外すとモデルを起動するので、架空案件の手順では実行しません。

### 4. 訂正する

```sh
nexusmith preview "$case_dir" F-012 100000000 --reason "見積書の年間保守費が訂正された"
nexusmith confirm "$case_dir" CHG-001
nexusmith apply "$case_dir" CHG-001
nexusmith build "$case_dir"
```

訂正前の資料は元のフォルダーに残ります。

### 5. レビューする

```sh
nexusmith verify "$case_dir"
nexusmith review "$case_dir"
nexusmith package "$case_dir"
```

モデルを起動していないため、`package` は `SPECIALIST_REQUIRED` と `APPROVAL_REQUIRED` で `held` を返します。これは正常です。専門家の回答と承認を模擬して `ready` まで進める流れは、手順の最後にある自動検証で確認します。

### 6. 引き継ぐ

もう一方のホスト、または別の担当者が同じ案件フォルダーを開きます。

```sh
nexusmith resume "$case_dir"
nexusmith history "$case_dir" --revision 1
```

`project_uid` と現在のフォルダーが引き継ぎ前と同じで、版1に訂正前の値が残っていることを確かめます。

### 7. 復旧する

```sh
cp -R "$case_dir" "$store/backup"
rm -r "$case_dir"
cp -R "$store/backup" "$case_dir"
nexusmith verify "$case_dir"
nexusmith resume "$case_dir"
```

導入が中断した場合の復旧は、展開先で `sh scripts/nexusmith setup` をやり直します。準備が終わっていない環境では、各コマンドは終了コード22で止まります。

### 8. 利用を終える

```sh
nexusmith retention-audit "$store" --deadline 2027-01-31T00:00:00+09:00 > "$work/retention.json"
rm -r "$case_dir" "$store/backup"
nexusmith retention-audit "$store" --baseline "$work/retention.json"
rm -r "$work"
```

再確認で `empty` が `true` になれば、その場所には何も残っていません。物理的な消去は確認できないため、`physical_erasure_verified` は常に `false` です。ホストからプラグインを外す操作は各ホストの手順に従います。

### 自動検証

同じ流れを、専門家の回答と承認を模擬して一度に確かめます。モデルは起動しません。

```sh
python -m unittest tests.test_readiness -v
```

承認が何も決まっていない状態で、導入物の確認、初回提案、訂正、検証、納品候補の `ready`、引き継ぎ、破損の検出と復元、削除の再確認までを通します。終了後も区分ごとの可否が変わらないことを確かめます。

## 制限

- `readiness` は証跡ファイルの内容を信頼します。承認者の本人確認、署名の検証、組織の監査記録との照合は行いません。証跡は信頼できる担当者と検査ジョブが用意してください。
- 結果が `allowed` でも、利用の許可にはなりません。記録された証跡と承認がそろっていることを示すだけです。
- 現在の配布前検査は配布を常に保留し、第三者の権利と名称の確認を保留理由に加えます。このため社内案件と顧客試用は、証跡がそろっても `held` です。
- 自動検証の専門家と承認は模擬です。実際のホストへの導入、導入後の権限試験と復旧試験は別に実施し、その結果を `records` に記録します。
- 情報区分は申告に基づきます。案件に入力された内容を読んで区分を判定する機能はありません。
