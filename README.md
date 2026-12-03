# ergo-context-demo

re:Invent 2026 で発表された **Amazon Ergo**（Amazon Bedrock の基盤モデル）と **AWS Context**（業務データの context graph）を両方使う最小の CLI デモです。

同じ業務質問を Ergo に 2 回投げ、AWS Context から取った文脈が答えをどう変えるかを比べます。

- **A: Ergo のみ**: テーブルの列名と型だけを渡す。
- **B: Ergo + AWS Context**: A と同じ入力に、AWS Context `AgenticRetrieve` の出力をそのまま（加工せずに）追加する。

どちらの arm でも Ergo に SQL を 1 本書かせ、その SQL を AWS Context `ExecuteSql` で実データに対して実行します。最後に、CSV からローカルで計算した正解と並べて表示します。

検証日は 2026-12-02 です。

## 実行結果の要約

### 質問 1: 「2026年11月の関西のプラチナ会員の正味売上（税込・円）はいくら？」

[transcripts/01_kansai_platinum_net_sales.md](transcripts/01_kansai_platinum_net_sales.md)

| | Ergo が書いた条件 | ExecuteSql の結果 |
|---|---|---|
| A: Ergo のみ | `rgn='kansai'`、`seg_cd='platinum'`、`st=1`、`SUM(amt)`（amt を税込・円と仮定） | **0**（コードの推測が外れ、1 行も一致しない） |
| B: Ergo + Context | `rgn='KNS'`、`seg_cd='P'`、`st=1`、`SUM(amt)*100*1.10` | **134,860** |
| 正解（CSV から計算） | | **134,860** |

B が使った「`P` がプラチナ会員」「`KNS` が関西」「amt は税抜・100 円単位」「正味売上は st=1 のみ」の 4 点は、Context が返した concept/metric node から取られています。

### 質問 2: 「2026年10月にキャンセルされた受注は何件？」

[transcripts/02_cancel_count_oct.md](transcripts/02_cancel_count_oct.md)

| | 条件 | 結果 |
|---|---|---|
| A: Ergo のみ | `st=9`（Ergo は「`9` をキャンセルと仮定」と明記した） | **0** |
| B: Ergo + Context | `st=2`（Context の「正味売上」metric の説明にある「キャンセル(st=2)」に基づく） | **9** |
| 正解 | | **9** |

A の推測は実行ごとに変わります。同じ質問を先に試したときは、A が `st=2` と推測して偶然 9 件で正解しました。B は 2 回の実行の両方で同じ根拠から同じ条件を書き、正解しました。

## 構成

```
data/*.csv ──> S3 ──> Glue Data Catalog (ergo_context_demo.cst_mst / trx_hdr)
                              │  列コメントに業務上の意味を記載
                              ▼
               AWS Context connection (GLUE_DATA_CATALOG, accessConfig = IAM role)
                              │
                              ▼
               AWS Context agent context (AWS managed "data" ontology)
                 ▲  StartTask(importDataDictionary) で業務用語とルールを投入
                 │
ask.py ── AgenticRetrieve ──┘   ── Converse ──> Bedrock global.amazon.ergo-1.0
       └─ ExecuteSql（Ergo が書いた SQL を実行）
```

| ファイル | 役割 |
|---|---|
| `config.py` | 名前、リージョン、テーブル定義（列の意味を含む） |
| `setup_resources.py` | S3、Glue、IAM ロール 2 つ、Context の connection と agent context を作り、データ辞書を import する |
| `ask.py` | A/B の実行、ExecuteSql、正解との比較、トランスクリプトの保存 |
| `teardown.py` | 作ったリソースを全部消し、消えたことを確認する |
| `tools/shape.py` | boto3 の `context` サービスモデルの入力 shape を表示する調査用スクリプト |

## アクセス経路の調査結果

### Amazon Ergo

- 提供形態は Amazon Bedrock の基盤モデル `amazon.ergo-1.0`（Provider: Amazon、テキスト入出力、`startOfLifeTime` は 2026-12-01）。
- `inferenceTypesSupported` は `INFERENCE_PROFILE` だけで、オンデマンドの直接呼び出しはできない。システム定義の inference profile **`global.amazon.ergo-1.0`** を使う。
- ap-northeast-1、us-east-1、us-west-2 のいずれでも `list-foundation-models` に出る。Converse は ap-northeast-1 と us-east-1 で成功した。このデモは us-east-1 で呼んでいる。
- Converse の応答の `content` は、先頭が `reasoningContent`（中身は redacted）で、その後に `text` が続く。回答を読むときは `content[0]` ではなく `text` ブロックを取る必要がある。
- 料金（Pricing API、us-east-1、global-standard）: 入力 $0.001 / 1K tokens、出力 $0.003 / 1K tokens。

### AWS Context

- **API**: boto3 / botocore **1.44.17** にサービス名 `context`（API version 2022-07-26、endpoint `https://context.<region>.amazonaws.com`）として入っている。AWS CLI v2.34.24 にも、pip で入れた最新の `awscli`（v1）にも `context` コマンドはなかった。このデモは boto3 だけで呼んでいる。
- **リージョン**: ap-northeast-1 では `AccessDeniedException: AWS Context is not enabled for this account.` になる（`ListOntologies` だけは 200 を返す）。us-east-1 と us-west-2 では使える。このデモは **us-east-1** を使う。
- **データソースの種類**: `CreateConnection` の `dataSource.type` に指定できるのは `GLUE_DATA_CATALOG`、`BEDROCK_KNOWLEDGE_BASE`、`DATABRICKS`、`SNOWFLAKE` の 4 つ。Aurora、DynamoDB、Redshift などは Glue Data Catalog（または Glue connection）経由で扱う。今回は最も軽い **S3 の CSV と Glue テーブル**を使った。
- **ontology**: Glue の connection では、AWS 管理の `data` ontology しか対応付けられない。ID の `data` だけを渡すと「Custom ontologies are supported only on Bedrock Knowledge Base connections」で拒否される。**ARN `arn:aws:context:us-east-1::ontology/data` で指定する**必要がある。
- **scope**: パスの level は `glueService=GLUE`、`glueDatabase=<db>` の順に書く（`database` という level は拒否される）。
- **SSO セッションからの検索**: IAM Identity Center の SSO ロールのまま `AgenticRetrieve` や `ExecuteSql` を呼ぶと、次のエラーで拒否される。
  `AccessDeniedException: The Glue Data Catalog source was not queried because this IAM Identity Center sign-in uses the legacy experience of trusted identity propagation, which AWS Context doesn't support for Lake Formation. Turn on Simplified trusted identity propagation in IAM Identity Center, then sign in again.`
  Identity Center の設定はアカウント全体に影響するので変えていない。代わりに、`ask.py` は普通の IAM ロール `ergo-context-demo-app` を assume してから呼ぶ。
  connection に `accessConfig.iamRole` を付けただけでは解消しなかった。ただし、付けておくと Context はそのロールで Glue を読む（CloudTrail で確認）。`accessConfig` は後から足せないので、connection を作り直す必要がある。
- **ExecuteSql**: SQL 方言は PostgreSQL 互換（Calcite）。テーブルは `"arn:aws:glue:...:table/db/t"` のように、**引用符で囲んだ Glue テーブル ARN** で参照する。`db.table` の形式は解決されない。
- **料金**（Pricing API、us-east-1）: agent operation が $0.04 / Agent Unit、graph storage が $5 / GB-month。

### 動いていない部分（境界）

- **Glue カタログの自動同期で、テーブルや列の node が graph に入ることは確認できなかった。** connection と agent context は ACTIVE になり、CloudTrail では Glue が ingestion ロールの AssumeRole に成功していた。それでも、最初の agent context では作成（06:08 JST）から削除（06:22 JST）までの約 14 分間、作り直した現在の agent context では作成（06:22 JST）から 06:26 JST までの間、`SearchAgentContext` で `trx_hdr` などを検索して 0 件のままだった。そのため Context の `AgenticRetrieve` は「trx_hdr がデータソースとして登録されていない」と答えている（トランスクリプトの `answer` を参照）。
- このデモで graph に入っている業務知識は、すべて **`StartTask(importDataDictionary)` で import した 4 node**（concept: プラチナ会員・関西・税込額、metric: 正味売上）から来ている。データ辞書のうち表の部分（列ごとの説明）は node にならず、「業務用語とルール」の箇条書きだけが node になった。
- AgenticRetrieveStream、curation policy、trace 分析、ontology induction は試していない。
- 2026-12-03 に Glue からの取り込みを再確認した結果と、そこから分かったことは [INSIGHTS.md](INSIGHTS.md) にまとめた。

## 動かし方

前提: Python 3.11 以上、管理者相当の AWS 認証情報、AWS Context が有効なリージョン（us-east-1 か us-west-2）。

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python setup_resources.py          # 数分。IDs は state.json に保存される
.venv/bin/python ask.py "2026年11月の関西のプラチナ会員の正味売上（税込・円）はいくら？" \
    --truth kansai_platinum_nov_net_taxin --out transcripts/01_kansai_platinum_net_sales.md
.venv/bin/python ask.py "2026年10月にキャンセルされた受注は何件？" \
    --truth cancel_count_oct --out transcripts/02_cancel_count_oct.md
.venv/bin/python teardown.py                 # 全部消す
```

`--truth` は省略できます。省略すると正解との比較は行いません。

2026-12-02 に、`teardown.py` で全部消してから `setup_resources.py` で作り直し、2 問を流す一巡を通しました。上の結果とトランスクリプトは、その一巡で得たものです。

## 残したリソースと課金

2026-12-02 の時点で、アカウント 211125720454 の **us-east-1** に次のリソースを残しています。手元で再実行できるようにするためです。

| リソース | 名前 / ID | 費用の目安 |
|---|---|---|
| AWS Context agent context | `ac-8841e51f09de4b32ba7be9caf6fb583b`（ergo-context-demo） | graph storage $5/GB-month。データは数 KB なので月 $0.01 未満 |
| AWS Context connection | `conn-e65e343b1c044cddbbe3eda2d792695b`（ergo-context-demo-glue） | 単体の課金は見当たらない |
| S3 バケット | `ergo-context-demo-211125720454-us-east-1`（CSV 2 本、約 10 KB） | ほぼ $0 |
| Glue データベース | `ergo_context_demo`（テーブル 2 つ） | 無料枠内 |
| IAM ロール | `ergo-context-demo-context-ingestion`、`ergo-context-demo-app` | 無料 |

置いておくだけなら、合計の目安は **月 $0.01 未満**です。課金が増えるのは呼び出したときです。1 回の `ask.py` で、Context が AgenticRetrieve 1 回と ExecuteSql 2 回（$0.04 / Agent Unit）、Ergo が約 5K tokens を使います。

消すときは `.venv/bin/python teardown.py` を実行します（`state.json` が必要です）。`state.json` がない場合は、上の表の ID を使ってコンソールか API で消してください。
