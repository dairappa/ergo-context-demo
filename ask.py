"""Ask a business question twice and compare: Ergo alone vs Ergo + AWS Context.

Both arms get the same question and the same raw schema (column names and
types only). The only difference: the "with context" arm also gets the
verbatim output of AWS Context AgenticRetrieve. Each arm makes Ergo write
one SQL query; the query runs through AWS Context ExecuteSql, and the result
is compared with a ground truth computed locally from the CSV files.

usage: python ask.py "<question>" [--truth KEY] [--out transcripts/x.md]
"""
import argparse
import csv
import datetime
import json
import re

import boto3

from config import ACCOUNT, APP_ROLE_NAME, ERGO_MODEL_ID, GLUE_DB, REGION, STATE_FILE, TABLES

APP_ROLE = f"arn:aws:iam::{ACCOUNT}:role/{APP_ROLE_NAME}"


def app_session():
    # Context rejects IAM Identity Center sessions that use the legacy trusted
    # identity propagation experience, so call it from a plain IAM role session.
    cr = boto3.client("sts").assume_role(RoleArn=APP_ROLE, RoleSessionName="ergo-context-demo")["Credentials"]
    return boto3.Session(aws_access_key_id=cr["AccessKeyId"], aws_secret_access_key=cr["SecretAccessKey"],
                         aws_session_token=cr["SessionToken"], region_name=REGION)


def table_arn(t):
    return f"arn:aws:glue:{REGION}:{ACCOUNT}:table/{GLUE_DB}/{t}"


def raw_schema():
    lines = []
    for t, spec in TABLES.items():
        cols = ", ".join(f"{n} {ty}" for n, ty, _ in spec["columns"])
        lines.append(f'"{table_arn(t)}" ({cols})')
    return "\n".join(lines)


def ergo(bedrock, prompt):
    r = bedrock.converse(modelId=ERGO_MODEL_ID, messages=[{"role": "user", "content": [{"text": prompt}]}],
                         inferenceConfig={"maxTokens": 4000})
    # content[0] is a redacted reasoning block; the answer is the text block.
    text = "".join(b["text"] for b in r["output"]["message"]["content"] if "text" in b)
    return text, r["usage"]


def extract_sql(text):
    m = re.search(r"```sql\s*(.*?)```", text, re.S | re.I)
    return (m.group(1) if m else text).strip().rstrip(";")


def run_sql(ctx, state, sql):
    tables = [{"glueTableArn": table_arn(t)} for t in TABLES]
    try:
        r = ctx.execute_sql(agentContextId=state["agentContextId"], connectionId=state["connectionId"],
                            query={"sql": {"statement": sql, "tables": tables}})
        r.pop("ResponseMetadata", None)
        return r
    except Exception as e:  # report the failure verbatim in the transcript
        return {"error": f"{type(e).__name__}: {e}"}


def ground_truth(key):
    cust = {r["cid"]: r for r in csv.DictReader(open("data/cst_mst.csv"))}
    orders = list(csv.DictReader(open("data/trx_hdr.csv")))
    if key == "kansai_platinum_nov_net_taxin":
        total = sum(int(o["amt"]) for o in orders
                    if o["st"] == "1" and o["ord_dt"].startswith("2026-11")
                    and cust[o["cid"]]["seg_cd"] == "P" and cust[o["cid"]]["rgn"] == "KNS")
        return round(total * 100 * 1.10)
    if key == "cancel_count_oct":
        return sum(1 for o in orders if o["st"] == "2" and o["ord_dt"].startswith("2026-10"))
    return None


PROMPT = """あなたはデータアナリストです。次のテーブルに対して、質問に答える SELECT 文を 1 本だけ書いてください。
SQL 方言は PostgreSQL 互換です。識別子はすべてダブルクォートで囲み、テーブルはスキーマに書いた ARN をそのままダブルクォートで囲んで参照してください（例: SELECT "oid" FROM "arn:...:table/db/t"）。末尾に ; は付けません。
SQL は ```sql ... ``` で囲み、そのあとに使った前提（列の意味、条件、単位）を箇条書きで短く書いてください。

## スキーマ
{schema}
{context}
## 質問
{question}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--truth")
    ap.add_argument("--out")
    a = ap.parse_args()

    state = json.load(open(STATE_FILE))
    s = app_session()
    bedrock, ctx = s.client("bedrock-runtime"), s.client("context")
    schema = raw_schema()
    out = [f"# {a.question}", "", f"- 実行日時: {datetime.datetime.now().isoformat(timespec='seconds')}",
           f"- リージョン: {REGION} / モデル: {ERGO_MODEL_ID} / agent context: {state['agentContextId']}", ""]

    retrieval = ctx.agentic_retrieve(agentContextId=state["agentContextId"],
                                     messages=[{"role": "USER", "content": a.question}])
    retrieval.pop("ResponseMetadata", None)
    retrieval_json = json.dumps(retrieval, ensure_ascii=False, indent=1, default=str)
    out += ["## AWS Context AgenticRetrieve の出力（verbatim）", "", "```json", retrieval_json, "```", ""]

    arms = {
        "A: Ergo のみ（スキーマだけ）": "",
        "B: Ergo + AWS Context": f"\n## AWS Context から取得した業務コンテキスト\n```json\n{retrieval_json}\n```\n",
    }
    truth = ground_truth(a.truth) if a.truth else None
    for label, context in arms.items():
        text, usage = ergo(bedrock, PROMPT.format(schema=schema, context=context, question=a.question))
        sql = extract_sql(text)
        result = run_sql(ctx, state, sql)
        out += [f"## {label}", "", "### Ergo の回答", "", text.strip(), "",
                "### ExecuteSql の結果", "", "```json", json.dumps(result, ensure_ascii=False, default=str)[:3000], "```",
                f"(Ergo usage: {usage})", ""]
        print(f"\n===== {label}\n{sql}\n-> {json.dumps(result, ensure_ascii=False, default=str)[:600]}")
    if truth is not None:
        out += ["## 正解（CSV からローカルで計算）", "", f"`{truth}`", ""]
        print(f"\n===== ground truth: {truth}")
    md = "\n".join(out)
    if a.out:
        open(a.out, "w").write(md)
        print(f"saved {a.out}")


if __name__ == "__main__":
    main()
