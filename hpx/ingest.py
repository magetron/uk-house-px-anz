"""Stage 1: raw CSV -> typed Parquet."""
from __future__ import annotations

import re

import pandas as pd

from . import config, db
from .config import posix

# Official column order, from "Explanations of column headers in the PPD" (gov.uk). The CSV has no header row.
PPD_COLUMNS = [
    "transaction_id", "price", "date_of_transfer", "postcode", "property_type", "old_new", "duration",
    "paon", "saon", "street", "locality", "town_city", "district", "county",
    "ppd_category_type", "record_status",
]


def ingest_ppd(con) -> None:
    out = config.work("ppd")
    names = ", ".join(f"'{c}'" for c in PPD_COLUMNS)
    with db.step("ingest Price Paid Data"):
        con.execute(f"""
        COPY (
          WITH raw AS (
            SELECT * FROM read_csv('{posix(config.PPD_CSV)}', header = false, all_varchar = true,
                                   names = [{names}])
          ), typed AS (
            SELECT
              trim(transaction_id, '{{}}')                                   AS transaction_id,
              CAST(price AS BIGINT)                                         AS price,
              CAST(strptime(date_of_transfer, '%Y-%m-%d %H:%M') AS DATE)    AS sale_date,
              nullif(upper(trim(postcode)), '')                             AS postcode,
              property_type                                                 AS ptype,      -- D S T F O
              old_new = 'Y'                                                 AS new_build,
              duration,                                                                    -- F L U
              nullif(trim(paon), '')     AS paon,
              nullif(trim(saon), '')     AS saon,
              nullif(trim(street), '')   AS street,
              nullif(trim(locality), '') AS locality,
              nullif(trim(town_city), '') AS town_city,
              nullif(trim(district), '') AS district,
              nullif(trim(county), '')   AS county,
              ppd_category_type          AS ppd_category,                                  -- A standard, B additional
              record_status
            FROM raw
          )
          SELECT *,
            md5(concat_ws('|', coalesce(postcode, ''), coalesce(saon, ''), coalesce(paon, ''), coalesce(street, '')))
              AS property_id
          FROM typed
        ) TO '{posix(out)}' (FORMAT parquet, COMPRESSION zstd)
        """)
    print(con.sql(f"SELECT count(*) AS sales, min(sale_date), max(sale_date) FROM '{posix(out)}'").fetchall())


EPC_NUMERIC = {
    "total_floor_area": "DOUBLE", "number_habitable_rooms": "INTEGER", "number_heated_rooms": "INTEGER",
    "current_energy_efficiency": "INTEGER", "flat_storey_count": "INTEGER", "extension_count": "INTEGER",
    "number_open_fireplaces": "INTEGER", "floor_height": "DOUBLE", "multi_glaze_proportion": "DOUBLE",
    "co2_emiss_curr_per_floor_area": "DOUBLE",
}
EPC_TEXT = [
    "certificate_number", "address1", "address2", "address3", "posttown", "local_authority", "constituency",
    "region", "country", "property_type", "built_form", "construction_age_band", "current_energy_rating",
    "tenure", "transaction_type", "floor_level", "flat_top_storey", "main_fuel", "mains_gas_flag",
    "glazed_type", "mechanical_ventilation", "solar_water_heating_flag", "uprn_source",
]


def ingest_epc(con) -> None:
    out = config.work("epc")
    numeric = ",\n".join(f"try_cast({c} AS {t}) AS {c}" for c, t in EPC_NUMERIC.items())
    text = ",\n".join(f"nullif(trim({c}), '') AS {c}" for c in EPC_TEXT)
    with db.step("ingest EPC certificates"):
        con.execute(f"""
        COPY (
          WITH raw AS (
            SELECT * FROM read_csv('{posix(config.EPC_GLOB)}', header = true, all_varchar = true,
                                   union_by_name = true)
          ), typed AS (
            SELECT
              {text},
              {numeric},
              nullif(upper(trim(postcode)), '')          AS postcode,
              nullif(trim(uprn), '')                      AS uprn,
              try_cast(lodgement_date AS DATE)            AS lodgement_date,
              try_cast(inspection_date AS DATE)           AS inspection_date
            FROM raw
          )
          SELECT *,
            CASE WHEN uprn IS NOT NULL THEN 'U' || uprn
                 ELSE 'A' || md5(concat_ws('|', coalesce(postcode, ''), coalesce(address1, ''),
                                           coalesce(address2, ''), coalesce(address3, '')))
            END AS epc_prop_id,
            -- construction_age_band holds bands ("England and Wales: 1930-1949") or, on newer certificates, a year.
            CASE
              WHEN regexp_full_match(construction_age_band, '[0-9]{{4}}') THEN CAST(construction_age_band AS INTEGER)
              WHEN construction_age_band ILIKE '%before 1900%' THEN 1890
              WHEN regexp_matches(construction_age_band, '[0-9]{{4}}-[0-9]{{4}}') THEN
                (CAST(regexp_extract(construction_age_band, '([0-9]{{4}})-([0-9]{{4}})', 1) AS INTEGER)
               + CAST(regexp_extract(construction_age_band, '([0-9]{{4}})-([0-9]{{4}})', 2) AS INTEGER)) // 2
              WHEN regexp_matches(construction_age_band, '[0-9]{{4}} onwards') THEN
                CAST(regexp_extract(construction_age_band, '([0-9]{{4}})', 1) AS INTEGER) + 3
            END AS build_year_est
          FROM typed
          WHERE lodgement_date IS NOT NULL
        ) TO '{posix(out)}' (FORMAT parquet, COMPRESSION zstd)
        """)
    print(con.sql(f"SELECT count(*) certs, count(DISTINCT epc_prop_id) props, min(lodgement_date), max(lodgement_date) "
                  f"FROM '{posix(out)}'").fetchall())


def ingest_hpi(con) -> None:
    """UK HPI full file -> long table (area_code, month, ptype in ALL/D/S/T/F, idx)."""
    out = config.work("hpi")
    src = config.hpi_csv()
    with db.step(f"ingest UK HPI ({src.name})"):
        con.execute(f"""
        COPY (
          UNPIVOT (
            SELECT AreaCode AS area_code, RegionName AS area_name,
                   CAST(strptime(Date, '%d/%m/%Y') AS DATE) AS month,
                   try_cast("Index" AS DOUBLE)            AS "ALL",
                   try_cast(DetachedIndex AS DOUBLE)      AS "D",
                   try_cast(SemiDetachedIndex AS DOUBLE)  AS "S",
                   try_cast(TerracedIndex AS DOUBLE)      AS "T",
                   try_cast(FlatIndex AS DOUBLE)          AS "F"
            FROM read_csv('{posix(src)}', header = true, all_varchar = true)
          ) ON "ALL", "D", "S", "T", "F" INTO NAME ptype VALUE idx
        ) TO '{posix(out)}' (FORMAT parquet)
        """)
    print(con.sql(f"SELECT count(*), count(DISTINCT area_code), max(month) FROM '{posix(out)}'").fetchall())


_MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
                                       "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}


def ingest_cpih(con) -> None:
    """ONS time-series CSV mixes yearly, quarterly and monthly rows; keep the monthly ones."""
    out = config.work("cpih")
    rows = []
    for line in config.CPIH_CSV.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r'"(\d{4}) ([A-Z]{3})","([\d.]+)"', line.strip())
        if m:
            rows.append((pd.Timestamp(int(m[1]), _MONTHS[m[2]], 1), float(m[3])))
    df = pd.DataFrame(rows, columns=["month", "cpih"])
    df["month"] = df["month"].dt.date
    con.register("cpih_df", df)
    con.execute(f"COPY (SELECT * FROM cpih_df ORDER BY month) TO '{posix(out)}' (FORMAT parquet)")
    print(f"[hpx] CPIH: {len(df)} months, {df.month.min()} to {df.month.max()}")


def run() -> None:
    con = db.connect()
    ingest_hpi(con)
    ingest_cpih(con)
    ingest_ppd(con)
    ingest_epc(con)
