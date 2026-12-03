# インサイト: AWS Context のグラフと、このデモで起きていたこと

このデモ（[README.md](README.md)）を 2026-12-02 に作り、2026-12-03 の朝に Glue からの取り込みを再確認しました。その過程で分かったことをまとめます。

各節では、次の 3 つを書き分けます。

- **観測**: API の応答、ログ、CloudTrail で確認した事実。
- **理解**: サービスの仕組みについての理解。このデモでは直接確かめていない部分を含む。
- **解釈**: 観測から推した結論。

時刻はすべて JST です。対象はアカウント 211125720454 の us-east-1 です。

## 1. AWS Context のグラフモデル

### 理解

- グラフは 1 つ（agent context）である。
- ノードは大きく 2 種類ある。
  - **データノード**: ソース側にある物理的な実物。データベース、テーブル、列、ドキュメントなど。
  - **オントロジー型ノード**: Customer や Order のような業務概念。
- サービスは、この 2 種類のノードをリンクでつなぐ。
- データ辞書は、グラフへの入力経路の 1 つである。辞書の定義は、意味の側（業務概念）として取り込まれる。
- 取り込み、インポート、フィードバックは、どれも **change set** になる。change set は curation ポリシーのゲートを通り、自動適用、レビュー保留、破棄のいずれかになる。
- テーブルのデータそのものは Context にコピーされない。取り込まれるのはメタデータだけである。実データが要るときは、Context がソースに直接クエリする。

### このデモで確かめた範囲

| 項目 | 状況 |
|---|---|
| 辞書のインポートが change set になり、PUBLISHED まで進む | 確認した（2 章） |
| 辞書の定義が業務概念のノード（concept / metric）になる | 確認した。4 node になった |
| 実データは Context にコピーされず、ソースに直接クエリする | 理解と矛盾しない。`ExecuteSql` は、引用符で囲んだ Glue テーブル ARN を参照して S3 上の CSV を集計した |
| データノード（テーブル・列）が作られる | **一度も観測していない**（2 章） |
| データノードと業務概念のリンク | 観測していない。データノードがないので、確かめようがなかった |
| curation ポリシー（自動適用、レビュー保留、破棄） | 試していない。辞書の change set 4 件は PUBLISHED になった。curation proposal は 0 件だった |

## 2. デモで観測したこと

### 2.1 辞書ルートは最後まで通った

元のデモの agent context `ac-8841e51f09de4b32ba7be9caf6fb583b`（connection `conn-e65e343b1c044cddbbe3eda2d792695b`）で、次の順に進んだ。

1. `StartTask(importDataDictionary)` を実行した（task `task-99bbf279c67c157f27c5c63f2c0e5c01`、task の createdAt は 12/02 06:23:50）。
2. change set が 4 件できた（時刻は各 change set の createdAt）。どれも `generatedBy=IMPORT_DATA_DICTIONARY_TASK` で、状態は PUBLISHED。

   | change set | 時刻 |
   |---|---|
   | `cs-c36dacc3a467681763141b8f998941de` | 12/02 06:24:32 |
   | `cs-1c81c45b78f947ae7db2a27de9e3ad5f` | 12/02 06:24:33 |
   | `cs-73930bb0e27ed8eea15c20f11aaaf001` | 12/02 06:24:33 |
   | `cs-fff023529a59b5c1587692b53a8e2ae9` | 12/02 06:24:34 |

3. 4 node（concept: プラチナ会員・関西・税込額、metric: 正味売上）が `AgenticRetrieve` で取れるようになった。node になったのは、辞書の「業務用語とルール」の箇条書きだけだった。表の部分（列ごとの説明）は node にならなかった。
4. その出力を渡した arm B では、Ergo の回答が 2 問とも正解になった（README の記録した一巡）。
   - 質問 1: A は 0、B は 134,860（正解 134,860）。
   - 質問 2: A は 0、B は 9（正解 9）。

   ただし、別の実行では A が質問 2 で `st=2` と推測し、偶然正解したことがある。A の推測は実行ごとに変わる。B は 2 回の実行で同じ根拠から同じ条件を書いた。

### 2.2 Glue ルートは一度もデータノードを作らなかった

次の局面で、データノードが現れるかを確かめた。

| 局面 | 期間 | 結果 |
|---|---|---|
| 12/02 の初回（最初の agent context） | 作成 06:08 から削除 06:22 までの約 14 分 | `SearchAgentContext` で `trx_hdr` などを検索し、0 件 |
| 12/02 の作り直し（現在の `ac-8841…`） | 作成 06:22 から 06:26 まで | 同上、0 件 |
| 12/03 朝の再確認（`ac-8841…`） | 06:37（作成から約 24 時間後） | 下の「0 件の中身」のとおり |
| 新規 v2 の connection と agent context（辞書は import していない） | 06:41:50 から 07:45:40 まで 5 分ごとに 14 回 | 14 回とも change set は全体で 0 件、検索も全語 0 件 |
| Glue テーブルの作り直し（07:09:18〜19 に `cst_mst` / `trx_hdr` を drop して create） | `ac-8841…` は 07:09:25 から 07:51:39 まで 9 回、v2 は上の 14 回のうち 07:13 以降 | どちらも変化なし |

v2 のリソース:

- IAM ロール `ergo-context-demo-context-ingestion-v2`（06:39:59 作成。trust とポリシーは元のロールと同じ）
- connection `conn-19bc90bbf8cb4d17a6ca67f964e370e6`（`ergo-context-demo-glue-v2`、06:40:20 作成。作成直後から ACTIVE）
- agent context `ac-8dac2b33e4194a54850a44893294a839`（`ergo-context-demo-v2`、06:40:21 作成、06:41:37 ACTIVE。ontology は `data`）

**0 件の中身**（12/03 の各回で共通）:

- `generatedBy=DATA_SOURCE_INGESTION` と `generatedBy=DATA_SOURCE_EXTRACTION` の change set は、DRAFT、PENDING、AUTHORIZED、SUPPRESSED、PUBLISHED、FAILED のどの状態でも 0 件だった。
- 07:53 の最終確認では、accessControl（ACL_RESTRICTED / NO_ACL）ごとに全状態を引き直しても 0 件だった。この回はログファイルがなく、再確認時の作業メモ（リポジトリ外の TIMELINE.md）の記載による。
- テーブル名と列名（`cst_mst`、`trx_hdr`、`seg_cd`、`rgn`、`reg_dt`、`ord_dt`、`amt`、`oid`、`cid`、`ergo_context_demo`）の検索で、テーブルや列のノードは 1 件も返らなかった。
  - `ac-8841…` では、`amt` だけが 2 件ヒットした。中身は辞書由来の concept（税込額、正味売上）だった。
  - 「cst_mst 顧客マスタ table」などの AUTO / SEMANTIC 検索が返したのも、辞書由来の 4 node だけだった。

12/02 の 2 回は検索で確かめただけで、change set を状態ごとには数えていない。

### 2.3 Discovery は AssumeRole したが、その後の動きは見えない

CloudTrail には、Glue（`glue.amazonaws.com`、セッション名 `AWSGlueDiscovery-*`）が取り込みロールを AssumeRole した記録が残っていた。

| 時刻 | 直前の出来事 | AssumeRole |
|---|---|---|
| 12/02 06:23:26 | Glue UpdateLineageNode（`cst_mst`） | **対応する AssumeRole なし** |
| 12/02 06:23:45 | Glue UpdateLineageNode（`trx_hdr`） | 元のロール ×1 |
| 12/02 06:30:26 | 元の connection 作成（06:22）から約 8 分後 | 元のロール ×2 |
| 12/02 06:30 〜 12/03 06:37 | — | 元のロールの AssumeRole なし |
| 12/03 06:47:46〜47 | v2 の作成（06:40）から約 7 分後 | v2 ロール ×2、**元のロールも ×2** |
| 12/03 07:10:37 / 07:10:50 | Glue UpdateLineageNode（作り直した `cst_mst` 07:10:36 / `trx_hdr` 07:10:49）の直後 | v2 ロール ×2、元のロール ×2（テーブルごと・connection ごとに 1 回） |
| 07:10:50 より後 | — | なし |

- AssumeRole はすべて成功し、エラーは記録されていなかった。
- 12/03 の Discovery の 8 セッション名で CloudTrail を引き直したが、AssumeRole の後に続く呼び出しは 0 件だった。
- connection と agent context は、どちらも終始 ACTIVE で、異常を示す表示はなかった（connection の subStatus は空）。
- 12/02 06:30 と 12/03 06:47 の AssumeRole は、connection の作成と agent context の ACTIVE のどちらがきっかけなのか区別できていない。

### 2.4 Context 自身も「概念の定義しか見つからない」と答えた

arm B の `AgenticRetrieve` の `answer`（トランスクリプト）には、Context 自身の報告がそのまま残っている。

> 必要なテーブルが見つかりませんでした。検索で見つかったのは概念の定義だけです。`trx_hdr`（受注ヘッダ）と `cst_mst`（顧客マスタ）のテーブルや列は、検索でもつながりをたどっても出てきませんでした。

（[transcripts/01_kansai_platinum_net_sales.md](transcripts/01_kansai_platinum_net_sales.md)。質問 2 の [transcripts/02_cancel_count_oct.md](transcripts/02_cancel_count_oct.md) でも同じ趣旨の答えだった。）

## 3. 解釈

ここから先は、2 章の観測から推した結論です。

- **今回のグラフには「意味の側」しかなかった。** 辞書の定義は業務概念のノードとして入った。一方、Glue から来るはずのテーブルと列（データの側）は来なかった。そのため、両者をつなぐリンクもできなかった。
- **Ergo が正解したのは、辞書の定義そのものを読んだからだと考えられる。** 物理メタデータの上でグラフをたどった結果ではない。根拠は次の 3 つ。
  - Context の `answer` が「見つかったのは概念の定義だけ」「つながりをたどっても出てこない」と述べている（2.4）。
  - テーブル名と列名は、arm A と同じ入力（列名と型）にすでに含まれていた。arm B で Context から新たに加わったのは、`P`、`KNS`、`amt*100*1.10`、`st=1` / `st=2` という値の意味だけである。
  - グラフの中には、テーブルや列のノードが 1 つもなかった（2.2）。

## 4. 未解決点と留保

- **止まっている場所は、外からは特定できない。** Discovery が AssumeRole の後に Context へ何かを送り、それが失敗したのか、そもそも何も送っていないのか、区別できない。CloudTrail の管理イベントには、AssumeRole より後の痕跡がない。
- AssumeRole のきっかけも一部はっきりしない。12/02 06:23:26 の `cst_mst` の lineage 更新には、対応する AssumeRole がなかった（2.3）。
- 観測した期間は 2026-12-02〜03 で、範囲はアカウント 211125720454 の us-east-1 だけである。サービスの挙動は今後変わりうる。
- 1 章の「理解」のうち、データノード、リンク、curation ポリシーは、このデモでは確かめていない。

## 5. 実務への示唆

観測した範囲で言えることだけを書きます。

- **取り込みが成功したかどうかは、connection の ACTIVE 表示では分からない。** 今回は connection も agent context も ACTIVE のまま、データノードは 1 つも入らなかった。change set の件数（特に `generatedBy=DATA_SOURCE_INGESTION` / `DATA_SOURCE_EXTRACTION`）を数えて確かめるのがよい。
- **辞書のインポートは、確実に動くブートストラップ経路だった。** `StartTask(importDataDictionary)` は 1 分たたずに PUBLISHED まで進み（06:23:50 → 06:24:34）、その内容は `AgenticRetrieve` ですぐ使えた。ただし、node になるのは「業務用語とルール」の箇条書きだけで、列ごとの説明の表は node にならなかった。

## 残っているリソース

再確認で作った v2 のリソース（2.2 の IAM ロール、connection、agent context）は消していません。元のデモのリソースとは別物で、`teardown.py` の対象にも入っていません。
