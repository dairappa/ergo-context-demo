# データ辞書: ergo_context_demo（小売の顧客・受注）

## テーブル ergo_context_demo.cst_mst

顧客マスタ。1 行が 1 顧客。

| 列 | 型 | 意味 |
|---|---|---|
| cid | string | 顧客 ID。trx_hdr.cid と結合する。 |
| nm | string | 顧客名 |
| seg_cd | string | 会員区分コード。P=プラチナ会員、S=一般会員、G=ゲスト。 |
| rgn | string | 地域コード。KNT=関東、KNS=関西、CBU=中部、KYS=九州、HKD=北海道。 |
| reg_dt | date | 会員登録日 |

## テーブル ergo_context_demo.trx_hdr

受注ヘッダ。1 行が 1 受注。社内ルール: 正味売上 は st=1（出荷完了）の受注だけを合計し、キャンセルと返品は含めない。税込額は amt*100*1.10 円で計算する。

| 列 | 型 | 意味 |
|---|---|---|
| oid | string | 受注 ID |
| cid | string | 顧客 ID。cst_mst.cid を参照する。 |
| ord_dt | date | 受注日 |
| amt | int | 税抜金額。単位は 100 円（amt=424 は 42,400 円）。 |
| st | int | 受注ステータス。1=出荷完了、2=キャンセル、3=返品。 |

## 業務用語とルール

- **正味売上**: trx_hdr.st=1（出荷完了）の受注だけを合計する。キャンセル(st=2)と返品(st=3)は含めない。
- **税込額**: amt は税抜・100 円単位。税込の円は amt*100*1.10。
- **プラチナ会員**: cst_mst.seg_cd='P'。
- **関西**: cst_mst.rgn='KNS'。
