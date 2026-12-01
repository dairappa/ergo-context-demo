import boto3

REGION = "us-east-1"
ACCOUNT = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
PREFIX = "ergo-context-demo"
BUCKET = f"{PREFIX}-{ACCOUNT}-{REGION}"
GLUE_DB = "ergo_context_demo"
ROLE_NAME = f"{PREFIX}-context-ingestion"
APP_ROLE_NAME = f"{PREFIX}-app"
CONNECTION_NAME = f"{PREFIX}-glue"
AGENT_CONTEXT_NAME = f"{PREFIX}"
ERGO_MODEL_ID = "global.amazon.ergo-1.0"
STATE_FILE = "state.json"

# Business meaning goes into the Glue column comments and into the data
# dictionary that setup imports into AWS Context. ask.py never passes it to
# Ergo directly: Ergo sees only column names and types, plus whatever
# AWS Context AgenticRetrieve returns.
TABLES = {
    "cst_mst": {
        "comment": "顧客マスタ。1 行が 1 顧客。",
        "columns": [
            ("cid", "string", "顧客 ID。trx_hdr.cid と結合する。"),
            ("nm", "string", "顧客名"),
            ("seg_cd", "string", "会員区分コード。P=プラチナ会員、S=一般会員、G=ゲスト。"),
            ("rgn", "string", "地域コード。KNT=関東、KNS=関西、CBU=中部、KYS=九州、HKD=北海道。"),
            ("reg_dt", "date", "会員登録日"),
        ],
    },
    "trx_hdr": {
        "comment": (
            "受注ヘッダ。1 行が 1 受注。"
            "社内ルール: 正味売上 は st=1（出荷完了）の受注だけを合計し、"
            "キャンセルと返品は含めない。税込額は amt*100*1.10 円で計算する。"
        ),
        "columns": [
            ("oid", "string", "受注 ID"),
            ("cid", "string", "顧客 ID。cst_mst.cid を参照する。"),
            ("ord_dt", "date", "受注日"),
            ("amt", "int", "税抜金額。単位は 100 円（amt=424 は 42,400 円）。"),
            ("st", "int", "受注ステータス。1=出荷完了、2=キャンセル、3=返品。"),
        ],
    },
}
