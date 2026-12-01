"""Stage 3: one row per sale with its EPC certificate, local price index, CPIH and previous sale."""
from __future__ import annotations

import json

from . import config, db
from .config import posix

CERT_COLS = [
    "certificate_number", "lodgement_date", "total_floor_area", "number_habitable_rooms", "number_heated_rooms",
    "property_type", "built_form", "build_year_est", "current_energy_rating", "current_energy_efficiency",
    "tenure", "floor_level", "flat_top_storey", "flat_storey_count", "extension_count", "number_open_fireplaces",
    "main_fuel", "mains_gas_flag", "glazed_type", "floor_height", "multi_glaze_proportion",
    "local_authority", "region", "country",
]
ENGLAND, WALES, ENGLAND_AND_WALES = "E92000001", "W92000004", "K04000001"
SMOOTH = 3   # months: a council's index relative to its region is averaged over this many latest months


def index_tables(con, hpi: str, ref, src: str) -> None:
    """TEMP TABLE avail (area_code, ptype): index series complete from Jan 1995 to the reference month.
    TEMP TABLE ref_lvl (area_code, ptype, idx_latest, idx_ref): the level each sale is moved to.

    A council's newest months rest on few registered sales and swing: from Jun to Sep 2026 the Kensington and Chelsea
    flat index fell 13.8% while London's fell 2.5%. So a council's reference level is its region's latest level times
    the council-to-region ratio averaged (geometric mean) over the last SMOOTH months. Regions, countries, and councils
    without a complete parent series keep their latest published level. `src` is a table of sales with la_code,
    region_code and country_code, which gives each council its region and country."""
    con.execute(f"""
    CREATE OR REPLACE TEMP TABLE avail AS
    SELECT area_code, ptype FROM '{hpi}'
    WHERE month BETWEEN DATE '1995-01-01' AND DATE '{ref}'
    GROUP BY ALL HAVING count(idx) = (SELECT count(DISTINCT month) FROM '{hpi}'
                                       WHERE month BETWEEN DATE '1995-01-01' AND DATE '{ref}')
    """)
    con.execute(f"""
    CREATE OR REPLACE TEMP TABLE ref_lvl AS
    WITH last AS (
      SELECT area_code, ptype, month, idx FROM '{hpi}'
      WHERE month > DATE '{ref}' - INTERVAL {SMOOTH} MONTH AND month <= DATE '{ref}' AND idx > 0
    ), latest AS (
      SELECT area_code, ptype, idx AS idx_latest FROM last WHERE month = DATE '{ref}'
    ), up AS (               -- a council's parent: its region, else its country, where that series is complete
      SELECT p.la_code AS area_code, a.ptype, coalesce(r.area_code, c.area_code) AS parent
      FROM (SELECT la_code, mode(region_code) AS region_code, mode(country_code) AS country_code
            FROM {src} WHERE la_code IS NOT NULL GROUP BY la_code) p
      JOIN avail a ON a.area_code = p.la_code
      LEFT JOIN avail r ON r.area_code = p.region_code AND r.ptype = a.ptype
      LEFT JOIN avail c ON c.area_code = p.country_code AND c.ptype = a.ptype
    ), rel AS (
      SELECT u.area_code, u.ptype, u.parent, exp(avg(ln(x.idx / y.idx))) AS ratio
      FROM up u
      JOIN last x ON x.area_code = u.area_code AND x.ptype = u.ptype
      JOIN last y ON y.area_code = u.parent AND y.ptype = u.ptype AND y.month = x.month
      WHERE u.parent IS NOT NULL AND u.parent <> u.area_code
      GROUP BY ALL HAVING count(*) = {SMOOTH}
    )
    SELECT l.area_code, l.ptype, l.idx_latest, coalesce(pl.idx_latest * rel.ratio, l.idx_latest) AS idx_ref
    FROM latest l
    LEFT JOIN rel USING (area_code, ptype)
    LEFT JOIN latest pl ON pl.area_code = rel.parent AND pl.ptype = rel.ptype
    """)


def run() -> None:
    con = db.connect()
    ppd, epc, match, hpi, cpih = (posix(config.work(n)) for n in ("ppd", "epc", "match", "hpi", "cpih"))
    out = config.work("sales")
    cols = ", ".join(CERT_COLS)

    with db.step("attach nearest EPC certificate to each sale"):
        con.execute(f"CREATE TEMP TABLE certs AS SELECT epc_prop_id, {cols} FROM '{epc}'")
        con.execute(f"""
        CREATE TEMP TABLE s AS
        SELECT p.*, m.epc_prop_id, m.pass AS match_pass
        FROM '{ppd}' p LEFT JOIN '{match}' m USING (property_id)
        """)
        # Latest certificate lodged on or before the sale ...
        con.execute(f"""
        CREATE TEMP TABLE sb AS
        SELECT s.transaction_id, {', '.join('c.' + c for c in CERT_COLS)}, true AS cert_before
        FROM (SELECT transaction_id, epc_prop_id, sale_date FROM s WHERE epc_prop_id IS NOT NULL) s
        ASOF JOIN certs c ON s.epc_prop_id = c.epc_prop_id AND s.sale_date >= c.lodgement_date
        """)
        # ... otherwise the earliest one after it.
        con.execute(f"""
        CREATE TEMP TABLE sa AS
        SELECT s.transaction_id, {', '.join('c.' + c for c in CERT_COLS)}, false AS cert_before
        FROM (SELECT transaction_id, epc_prop_id, sale_date FROM s WHERE epc_prop_id IS NOT NULL) s
        ASOF JOIN certs c ON s.epc_prop_id = c.epc_prop_id AND s.sale_date <= c.lodgement_date
        """)
        con.execute("""
        CREATE TEMP TABLE sc AS
        SELECT * FROM sb UNION ALL BY NAME SELECT * FROM (SELECT * FROM sa ANTI JOIN sb USING (transaction_id))
        """)

    with db.step("geography: certificate codes, or a district crosswalk for unmatched sales"):
        con.execute("""
        CREATE TEMP TABLE s2 AS
        SELECT s.*, sc.* EXCLUDE (transaction_id),
          sc.local_authority AS la_code,
          CASE WHEN sc.region = 'W99999999' THEN 'W92000004' ELSE sc.region END AS region_code,
          CASE sc.country WHEN 'England' THEN 'E92000001' WHEN 'Wales' THEN 'W92000004' END AS country_code
        FROM s LEFT JOIN sc USING (transaction_id)
        """)
        con.execute("""
        CREATE TEMP TABLE xwalk AS
        SELECT district, mode(la_code) AS x_la, mode(region_code) AS x_region, mode(country_code) AS x_country
        FROM s2 WHERE la_code IS NOT NULL GROUP BY district
        """)
        con.execute("""
        CREATE TEMP TABLE s3 AS
        SELECT * EXCLUDE (x_la, x_region, x_country) REPLACE (
                 coalesce(la_code, x_la) AS la_code,
                 coalesce(region_code, x_region) AS region_code,
                 coalesce(country_code, x_country) AS country_code)
        FROM s2 LEFT JOIN xwalk USING (district)
        """)

    with db.step("local UK HPI (LA x property type, fallback region, country) and CPIH"):
        ref = db.one(con, f"SELECT max(month) FROM '{hpi}'")[0]
        index_tables(con, hpi, ref, "s3")
        cpih_min, cpih_max = db.one(con, f"SELECT min(month), max(month) FROM '{cpih}'")
        con.execute(f"""
        CREATE TEMP TABLE s4 AS
        WITH k AS (
          SELECT s3.*,
            CASE WHEN ptype IN ('D', 'S', 'T', 'F') THEN ptype ELSE 'ALL' END AS ptype_idx,
            least(greatest(date_trunc('month', sale_date), DATE '1995-01-01'), DATE '{ref}')::DATE AS hpi_month,
            least(greatest(date_trunc('month', sale_date), DATE '{cpih_min}'), DATE '{cpih_max}')::DATE AS cpih_month
          FROM s3
        ), a AS (
          SELECT k.*,
            CASE WHEN a1.area_code IS NOT NULL THEN k.la_code
                 WHEN a2.area_code IS NOT NULL THEN k.region_code
                 WHEN a3.area_code IS NOT NULL THEN k.country_code
                 ELSE '{ENGLAND_AND_WALES}' END AS hpi_area
          FROM k
          LEFT JOIN avail a1 ON a1.area_code = k.la_code AND a1.ptype = k.ptype_idx
          LEFT JOIN avail a2 ON a2.area_code = k.region_code AND a2.ptype = k.ptype_idx
          LEFT JOIN avail a3 ON a3.area_code = k.country_code AND a3.ptype = k.ptype_idx
        )
        SELECT a.*, h.idx AS idx_sale, r.idx_ref,
               round(a.price * r.idx_ref / h.idx) AS price_adj,
               round(a.price * c_ref.cpih / c.cpih) AS price_real
        FROM a
        LEFT JOIN '{hpi}' h ON h.area_code = a.hpi_area AND h.ptype = a.ptype_idx AND h.month = a.hpi_month
        LEFT JOIN ref_lvl r ON r.area_code = a.hpi_area AND r.ptype = a.ptype_idx
        LEFT JOIN '{cpih}' c ON c.month = a.cpih_month
        CROSS JOIN (SELECT cpih FROM '{cpih}' WHERE month = DATE '{cpih_max}') c_ref
        """)

    with db.step("previous sale of the same property, and write sales.parquet"):
        con.execute(f"""
        COPY (
          SELECT *,
            lag(price_adj) OVER w                         AS prev_price_adj,   -- already in reference-month money
            lag(sale_date) OVER w                         AS prev_sale_date,
            lag(ptype) OVER w                             AS prev_ptype,
            lag(new_build) OVER w                         AS prev_new_build,
            row_number() OVER w - 1                       AS n_prev_sales
          FROM s4
          WINDOW w AS (PARTITION BY property_id ORDER BY sale_date, transaction_id)
        ) TO '{posix(out)}' (FORMAT parquet, COMPRESSION zstd)
        """)

    stats = con.sql(f"""
        SELECT year(sale_date) AS year, count(*) AS sales,
               round(avg((total_floor_area IS NOT NULL)::INT), 3) AS with_epc,
               round(avg((hpi_area = la_code)::INT), 3) AS local_index
        FROM '{posix(out)}' WHERE ppd_category = 'A' AND ptype <> 'O'
        GROUP BY 1 ORDER BY 1
    """).df()
    print(stats.to_string(index=False))
    config.report("sales_coverage.json").write_text(json.dumps(
        {"reference_month": str(ref), "by_year": stats.to_dict(orient="records")}, indent=2, default=str))
