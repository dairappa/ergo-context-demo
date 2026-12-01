"""Create the demo data source and the AWS Context graph over it.

Steps: S3 bucket + CSVs -> Glue database/tables (with business comments)
-> IAM ingestion role -> Context connection (GLUE_DATA_CATALOG)
-> Context agent context (AWS managed `data` ontology)
-> import a data dictionary (business terms and rules) into the graph
-> IAM app role that ask.py assumes to call Context and Ergo.
Idempotent enough to rerun; IDs are kept in state.json.
"""
import json
import os
import time

import boto3
from botocore.exceptions import ClientError

from config import (ACCOUNT, AGENT_CONTEXT_NAME, APP_ROLE_NAME, BUCKET, CONNECTION_NAME,
                    GLUE_DB, REGION, ROLE_NAME, STATE_FILE, TABLES)

s3 = boto3.client("s3", region_name=REGION)
glue = boto3.client("glue", region_name=REGION)
iam = boto3.client("iam")
ctx = boto3.client("context", region_name=REGION)


def load_state():
    return json.load(open(STATE_FILE)) if os.path.exists(STATE_FILE) else {}


def save_state(state):
    json.dump(state, open(STATE_FILE, "w"), indent=2)


def setup_s3():
    try:
        s3.create_bucket(Bucket=BUCKET)
    except ClientError as e:
        if e.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
            raise
    for t in TABLES:
        s3.upload_file(f"data/{t}.csv", BUCKET, f"data/{t}/{t}.csv")
    print(f"s3://{BUCKET} ready")


def setup_glue():
    try:
        glue.create_database(DatabaseInput={"Name": GLUE_DB, "Description": "ergo-context-demo の業務データ（小売の顧客と受注）"})
    except glue.exceptions.AlreadyExistsException:
        pass
    for t, spec in TABLES.items():
        table_input = {
            "Name": t,
            "Description": spec["comment"],
            "TableType": "EXTERNAL_TABLE",
            "Parameters": {"classification": "csv", "skip.header.line.count": "1", "comment": spec["comment"]},
            "StorageDescriptor": {
                "Columns": [{"Name": n, "Type": ty, "Comment": c} for n, ty, c in spec["columns"]],
                "Location": f"s3://{BUCKET}/data/{t}/",
                "InputFormat": "org.apache.hadoop.mapred.TextInputFormat",
                "OutputFormat": "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat",
                "SerdeInfo": {"SerializationLibrary": "org.apache.hadoop.hive.serde2.lazy.LazySimpleSerDe",
                              "Parameters": {"field.delim": ","}},
            },
        }
        try:
            glue.create_table(DatabaseName=GLUE_DB, TableInput=table_input)
        except glue.exceptions.AlreadyExistsException:
            glue.update_table(DatabaseName=GLUE_DB, TableInput=table_input)
    print(f"glue db {GLUE_DB} ready")


def setup_role():
    trust = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": ["glue.amazonaws.com", "context.amazonaws.com"]},
            "Action": ["sts:AssumeRole", "sts:TagSession"],
            "Condition": {"StringEquals": {"aws:SourceAccount": ACCOUNT}},
        }],
    }
    try:
        role = iam.create_role(RoleName=ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust))["Role"]
        time.sleep(10)
    except iam.exceptions.EntityAlreadyExistsException:
        role = iam.get_role(RoleName=ROLE_NAME)["Role"]
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": ["context:*"], "Resource": "*"},
            {"Effect": "Allow", "Action": ["glue:Get*", "glue:Search*", "glue:List*"], "Resource": "*"},
            {"Effect": "Allow", "Action": ["s3:GetObject", "s3:ListBucket"],
             "Resource": [f"arn:aws:s3:::{BUCKET}", f"arn:aws:s3:::{BUCKET}/*"]},
        ],
    }
    iam.put_role_policy(RoleName=ROLE_NAME, PolicyName="ingestion", PolicyDocument=json.dumps(policy))
    print(f"role {role['Arn']} ready")
    return role["Arn"]


def wait(get, label):
    while True:
        r = get()
        status = r.get("status")
        print(f"  {label}: {status} {r.get('subStatus', '') or ''} {r.get('statusReason', '') or ''}")
        if status not in ("CREATING", "UPDATING", "PENDING", "IN_PROGRESS"):
            return r
        time.sleep(15)


def setup_context(role_arn, state):
    if "connectionId" not in state:
        r = ctx.create_connection(
            name=CONNECTION_NAME,
            dataSource={"type": "GLUE_DATA_CATALOG",
                        "location": {"arn": f"arn:aws:glue:{REGION}:{ACCOUNT}:catalog"}},
            scope={"selectors": [{"path": [{"level": "glueService", "id": "GLUE"},
                                           {"level": "glueDatabase", "id": GLUE_DB}]}]},
            ingestionConfig={"roleArn": role_arn},
            # Without accessConfig, Context reads Glue with the caller's own
            # credentials. From an IAM Identity Center (SSO) session that fails
            # with "legacy experience of trusted identity propagation". With a
            # role here, Context assumes it to read the source instead.
            accessConfig={"iamRole": {"roleArn": role_arn}},
        )
        state["connectionId"] = r["id"]
        save_state(state)
    conn = wait(lambda: ctx.get_connection(connectionId=state["connectionId"]), "connection")

    if "agentContextId" not in state:
        r = ctx.create_agent_context(
            name=AGENT_CONTEXT_NAME,
            description="ergo-context-demo: retail customers and orders in Glue",
            connectionMappings=[{"connectionId": state["connectionId"],
                                 "ontologyMappings": [{"ontologyId": f"arn:aws:context:{REGION}::ontology/data"}]}],
        )
        state["agentContextId"] = r["id"]
        save_state(state)
    ac = wait(lambda: ctx.get_agent_context(agentContextId=state["agentContextId"]), "agent context")
    return conn, ac


def write_data_dictionary():
    lines = [f"# データ辞書: {GLUE_DB}（小売の顧客・受注）", ""]
    for t, spec in TABLES.items():
        lines += [f"## テーブル {GLUE_DB}.{t}", "", spec["comment"], "", "| 列 | 型 | 意味 |", "|---|---|---|"]
        lines += [f"| {n} | {ty} | {c} |" for n, ty, c in spec["columns"]]
        lines.append("")
    lines += ["## 業務用語とルール", "",
              "- **正味売上**: trx_hdr.st=1（出荷完了）の受注だけを合計する。キャンセル(st=2)と返品(st=3)は含めない。",
              "- **税込額**: amt は税抜・100 円単位。税込の円は amt*100*1.10。",
              "- **プラチナ会員**: cst_mst.seg_cd='P'。",
              "- **関西**: cst_mst.rgn='KNS'。", ""]
    open("data/data_dictionary.md", "w").write("\n".join(lines))


def import_data_dictionary(state):
    """Push business terms and rules into the graph with an IMPORT_DATA_DICTIONARY task."""
    if "dictTaskId" not in state:
        write_data_dictionary()
        r = ctx.start_task(
            agentContextId=state["agentContextId"], description="import data dictionary",
            inputConfiguration={"importDataDictionary": {"documents": [{
                "name": "data_dictionary.md", "contentType": "MARKDOWN",
                "content": open("data/data_dictionary.md", "rb").read()}]}})
        state["dictTaskId"] = r["id"]
        save_state(state)
    while True:
        t = ctx.get_task(agentContextId=state["agentContextId"], taskId=state["dictTaskId"])
        print(f"  data dictionary task: {t['status']} {t.get('statistics', '')}")
        if t["status"] not in ("PENDING", "RUNNING", "IN_PROGRESS"):
            return t
        time.sleep(15)


def setup_app_role():
    """A plain IAM role for ask.py. Context refuses retrieval from IAM Identity
    Center sessions that use legacy trusted identity propagation."""
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:root"}, "Action": "sts:AssumeRole"}]}
    try:
        iam.create_role(RoleName=APP_ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust))
        time.sleep(10)
    except iam.exceptions.EntityAlreadyExistsException:
        pass
    policy = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["context:AgenticRetrieve", "context:SearchAgentContext",
                                       "context:TraverseAgentContext", "context:ExecuteSql", "context:GetAgentContext"],
         "Resource": "*"},
        {"Effect": "Allow", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"], "Resource": "*"},
    ]}
    iam.put_role_policy(RoleName=APP_ROLE_NAME, PolicyName="app", PolicyDocument=json.dumps(policy))
    time.sleep(20)  # a fresh inline policy takes ~20 s before Context honors it
    print(f"app role {APP_ROLE_NAME} ready")


if __name__ == "__main__":
    state = load_state()
    setup_s3()
    setup_glue()
    role_arn = setup_role()
    conn, ac = setup_context(role_arn, state)
    import_data_dictionary(state)
    setup_app_role()
    print(json.dumps({"connectionId": state["connectionId"], "agentContextId": state["agentContextId"]}, indent=2))
