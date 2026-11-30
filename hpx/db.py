from __future__ import annotations

import os
import time
from contextlib import contextmanager

import duckdb

from . import config


def connect(memory_limit: str | None = None) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory_limit or os.environ.get('HPX_MEMORY', '40GB')}'")
    tmp = config.WORK / "duckdb-tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{config.posix(tmp)}'")
    con.execute("SET preserve_insertion_order = false")
    con.execute(f"SET threads = {config.THREADS}")
    register_macros(con)
    return con


def register_macros(con: duckdb.DuckDBPyConnection) -> None:
    # Upper-case, keep A-Z/0-9, collapse everything else to single spaces.
    con.execute(
        r"""CREATE OR REPLACE MACRO hpx_norm(s) AS
            trim(regexp_replace(upper(coalesce(s, '')), '[^A-Z0-9]+', ' ', 'g'))"""
    )
    con.execute(
        r"""CREATE OR REPLACE MACRO hpx_toks(s) AS
            list_distinct(list_filter(string_split(hpx_norm(s), ' '), lambda t: t <> ''))"""
    )
    # House/flat numbers: 12, 98A. Ordinals such as 1ST or 2ND are not numbers.
    con.execute(
        r"""CREATE OR REPLACE MACRO hpx_nums(s) AS
            list_sort(list_distinct(list_filter(string_split(hpx_norm(s), ' '),
                                                lambda t: regexp_full_match(t, '[0-9]+[A-Z]?'))))"""
    )


def one(con: duckdb.DuckDBPyConnection, sql: str) -> tuple:
    """First row of a query (DuckDB 2 relations have no fetchone())."""
    return con.execute(sql).fetchall()[0]


@contextmanager
def step(label: str):
    t = time.time()
    print(f"[hpx] {label} ...", flush=True)
    yield
    print(f"[hpx] {label} done in {time.time() - t:,.0f}s", flush=True)
