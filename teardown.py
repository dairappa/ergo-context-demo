"""Delete every resource that setup_resources.py created, then verify."""
import json
import os
import time

import boto3

from config import APP_ROLE_NAME, BUCKET, GLUE_DB, REGION, ROLE_NAME, STATE_FILE

ctx = boto3.client("context", region_name=REGION)
glue = boto3.client("glue", region_name=REGION)
s3 = boto3.resource("s3", region_name=REGION)
iam = boto3.client("iam")


def wait_gone(get, label):
    while True:
        try:
            print(f"  {label}: {get()['status']}")
        except ctx.exceptions.ResourceNotFoundException:
            print(f"  {label}: deleted")
            return
        time.sleep(10)


def delete_role(name):
    try:
        for p in iam.list_role_policies(RoleName=name)["PolicyNames"]:
            iam.delete_role_policy(RoleName=name, PolicyName=p)
        iam.delete_role(RoleName=name)
        print(f"role {name} deleted")
    except iam.exceptions.NoSuchEntityException:
        pass


state = json.load(open(STATE_FILE)) if os.path.exists(STATE_FILE) else {}
if "agentContextId" in state:
    try:
        ctx.delete_agent_context(agentContextId=state["agentContextId"])
    except ctx.exceptions.ResourceNotFoundException:
        pass
    wait_gone(lambda: ctx.get_agent_context(agentContextId=state["agentContextId"]), "agent context")
if "connectionId" in state:
    try:
        ctx.delete_connection(connectionId=state["connectionId"])
    except ctx.exceptions.ResourceNotFoundException:
        pass
    wait_gone(lambda: ctx.get_connection(connectionId=state["connectionId"]), "connection")

try:
    glue.delete_database(Name=GLUE_DB)
    print(f"glue db {GLUE_DB} deleted")
except glue.exceptions.EntityNotFoundException:
    pass

bucket = s3.Bucket(BUCKET)
try:
    bucket.objects.all().delete()
    bucket.delete()
    print(f"bucket {BUCKET} deleted")
except s3.meta.client.exceptions.NoSuchBucket:
    pass

delete_role(APP_ROLE_NAME)
delete_role(ROLE_NAME)
if os.path.exists(STATE_FILE):
    os.remove(STATE_FILE)

print("verify:",
      "agent contexts", len(ctx.list_agent_contexts()["items"]),
      "/ connections", len(ctx.list_connections()["items"]),
      "/ glue dbs", [d["Name"] for d in glue.get_databases()["DatabaseList"] if d["Name"] == GLUE_DB])
