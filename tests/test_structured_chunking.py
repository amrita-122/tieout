from typing import Any

from tieout.index.structured import ChunkingConfig, Draft, chunk_units, context_header, ntok


def u(
    uid: int, text: str, page: int = 0, sec: str = "PART I > Item 1", kind: str = "text", **kw: Any
) -> dict[str, Any]:
    return {
        "uid": uid,
        "kind": kind,
        "page_no": page,
        "section_path": sec,
        "text": text,
        "boxes": [{"page_no": page, "l": 1, "t": 2, "r": 3, "b": 4}],
        **kw,
    }


def table_unit(uid: int, n_rows: int, page: int = 1) -> dict[str, Any]:
    cols = ["", "FY2023", "FY2022"]
    rows = [[f"Line item {i}", str(i * 10), str(i * 9)] for i in range(n_rows)]
    meta = {
        "table_id": 0,
        "caption": "Income statement",
        "units": "USD",
        "scale": 10**6,
        "scale_phrase": "(in millions)",
        "period_columns": cols[1:],
        "columns": cols,
        "n_rows": n_rows,
        "continued_from": None,
    }
    return u(uid, "", page, kind="table", meta=meta, table={"columns": cols, "rows": rows})


def test_chunks_never_cross_page_or_section() -> None:
    units = [
        u(0, "Alpha. " * 10),
        u(1, "Beta. " * 10),
        u(2, "Gamma.", sec="PART I > Item 2"),
        u(3, "Delta.", page=1, sec="PART I > Item 2"),
    ]
    ds = chunk_units(units, ChunkingConfig(size=1000))
    assert [(d.page_no, d.section_path) for d in ds] == [
        (0, "PART I > Item 1"),
        (0, "PART I > Item 2"),
        (1, "PART I > Item 2"),
    ]
    assert ds[0].meta["unit_ids"] == [0, 1]


def test_size_budget_and_long_text_split() -> None:
    long = " ".join(f"Sentence number {i} about revenue." for i in range(200))
    ds = chunk_units([u(0, long)], ChunkingConfig(size=64))
    assert len(ds) > 5 and all(ntok(d.content) <= 64 for d in ds)


def test_skipped_units_are_not_chunked() -> None:
    ds = chunk_units([u(0, "toc", skip="toc"), u(1, "body")], ChunkingConfig())
    assert [d.content for d in ds] == ["body"]


def test_tables_split_with_headers_and_meta() -> None:
    ds = chunk_units([table_unit(0, 60)], ChunkingConfig(table_tokens=150))
    assert len(ds) > 1 and all(d.chunk_type == "table" for d in ds)
    hdr = ds[0].content.splitlines()[0]
    assert all(d.content.splitlines()[0] == hdr for d in ds)
    assert ds[1].meta["scale"] == 10**6 and ds[1].meta["part"] == 2
    assert ds[0].meta["row_range"][0] == 0 and ds[-1].meta["row_range"][1] == 60


def test_parent_child() -> None:
    text = " ".join(f"Sentence {i} on liquidity." for i in range(80))
    ds = chunk_units(
        [u(0, text), table_unit(1, 3, page=0)], ChunkingConfig(parent_child=True, child_size=40)
    )
    parent, table = ds
    assert parent.meta["role"] == "parent" and len(parent.children) > 3
    assert all(c.meta["role"] == "child" and c.page_no == parent.page_no for c in parent.children)
    assert table.meta["role"] == "leaf" and not table.children


class _Doc:
    doc_type = "10-K"
    fiscal_period = "FY2023"


def test_context_header() -> None:
    d = chunk_units([table_unit(0, 3)], ChunkingConfig())[0]
    h = context_header("Acme", _Doc(), d)  # type: ignore[arg-type]
    assert (
        h
        == "Acme | 10-K FY2023 | PART I > Item 1 | Table: Income statement | (in millions) | page 2"
    )
    t = Draft(0, "", "text", "x", [])
    assert context_header("Acme", _Doc(), t) == "Acme | 10-K FY2023 | page 1"  # type: ignore[arg-type]
