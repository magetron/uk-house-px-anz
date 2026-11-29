"""Stage 2: link Price Paid properties to EPC properties. See DESIGN.md, Approach 1."""
from __future__ import annotations

import json

from . import config, db
from .config import posix

PASS1_MIN_CONTAINMENT = 0.5     # numbers already agree exactly, so words only need to roughly agree
NAMED_MIN_CONTAINMENT = 0.75    # no numbers on either side ("ROSE COTTAGE"): words must agree strongly
NAMED_MIN_JACCARD = 0.5
PASS2_MIN_CONTAINMENT = 0.75    # looser number block, stricter words

_BEST = """
SELECT property_id, epc_prop_id, cont, jac, {pass_no} AS pass FROM (
  SELECT *, row_number() OVER w AS rn, lead(cont) OVER w AS cont2, lead(jac) OVER w AS jac2
  FROM {cand}
  WINDOW w AS (PARTITION BY property_id ORDER BY cont DESC, jac DESC)
) WHERE rn = 1
  AND (cont2 IS NULL OR cont > cont2 OR jac > jac2)     -- strictly better than the runner-up
  AND {accept}
"""

_SCORE = """
  max(len(list_intersect(p.toks, e.toks)) / greatest(len(p.toks), 1))                               AS cont,
  max(len(list_intersect(p.toks, e.toks)) / greatest(len(list_distinct(list_concat(p.toks, e.toks))), 1)) AS jac
"""


def run() -> None:
    con = db.connect()
    ppd, epc, out = posix(config.work("ppd")), posix(config.work("epc")), config.work("match")

    with db.step("prepare Price Paid properties"):
        con.execute(f"""
        CREATE TEMP TABLE pp AS
        SELECT property_id, postcode,
               hpx_nums(concat_ws(' ', saon, paon))          AS nums,
               hpx_toks(concat_ws(' ', saon, paon, street))  AS toks
        FROM (SELECT property_id, any_value(postcode) postcode, any_value(saon) saon,
                     any_value(paon) paon, any_value(street) street
              FROM '{ppd}' WHERE postcode IS NOT NULL GROUP BY property_id)
        """)
        con.execute("ALTER TABLE pp ADD COLUMN sig VARCHAR; UPDATE pp SET sig = array_to_string(nums, ' ')")

    with db.step("prepare EPC addresses"):
        con.execute(f"""
        CREATE TEMP TABLE ee AS
        SELECT epc_prop_id, postcode,
               hpx_nums(concat_ws(' ', address1, address2, address3)) AS nums,
               hpx_toks(concat_ws(' ', address1, address2, address3)) AS toks
        FROM (SELECT DISTINCT epc_prop_id, postcode, address1, address2, address3
              FROM '{epc}' WHERE postcode IS NOT NULL)
        """)
        con.execute("ALTER TABLE ee ADD COLUMN sig VARCHAR; UPDATE ee SET sig = array_to_string(nums, ' ')")

    with db.step("pass 1: same postcode, same house/flat numbers"):
        con.execute(f"""
        CREATE TEMP TABLE c1 AS
        SELECT p.property_id, e.epc_prop_id, {_SCORE}, any_value(p.sig = '') AS named
        FROM pp p JOIN ee e ON p.postcode = e.postcode AND p.sig = e.sig
        GROUP BY p.property_id, e.epc_prop_id
        """)
        accept = (f"((NOT named AND cont >= {PASS1_MIN_CONTAINMENT}) OR "
                  f"(named AND cont >= {NAMED_MIN_CONTAINMENT} AND jac >= {NAMED_MIN_JACCARD}))")
        con.execute("CREATE TEMP TABLE m1 AS " + _BEST.format(pass_no=1, cand="c1", accept=accept))

    with db.step("pass 2: same postcode, Price Paid numbers within EPC numbers"):
        con.execute(f"""
        CREATE TEMP TABLE c2 AS
        SELECT p.property_id, e.epc_prop_id, {_SCORE}
        FROM (SELECT * FROM pp ANTI JOIN m1 USING (property_id)) p
        JOIN ee e ON p.postcode = e.postcode
        WHERE len(p.nums) > 0 AND p.sig <> e.sig AND list_has_all(e.nums, p.nums)
        GROUP BY p.property_id, e.epc_prop_id
        """)
        con.execute("CREATE TEMP TABLE m2 AS " + _BEST.format(
            pass_no=2, cand="c2", accept=f"cont >= {PASS2_MIN_CONTAINMENT}"))

    con.execute(f"COPY (SELECT * FROM m1 UNION ALL SELECT * FROM m2) TO '{posix(out)}' (FORMAT parquet)")
    write_stats(con)


def write_stats(con) -> None:
    ppd, match = posix(config.work("ppd")), posix(config.work("match"))
    n_pp = db.one(con, f"SELECT count(DISTINCT property_id) FROM '{ppd}' WHERE postcode IS NOT NULL")[0]
    n1, n2 = db.one(con, f"SELECT count(*) FILTER (pass = 1), count(*) FILTER (pass = 2) FROM '{match}'")
    stats = {"ppd_properties": n_pp, "matched_pass1": n1, "matched_pass2": n2,
             "match_rate": round((n1 + n2) / n_pp, 4)}
    print("[hpx] match:", stats)
    config.report("match_stats.json").write_text(json.dumps(stats, indent=2))
