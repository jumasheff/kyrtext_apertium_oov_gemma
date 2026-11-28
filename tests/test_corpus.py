import pyarrow as pa
import pyarrow.parquet as pq

from kyrtext_oov.corpus import sample_rows


def _write(path, ids, row_group_size):
    t = pa.table({"id": ids, "text": [f"т{i}" for i in ids], "source": ["s"] * len(ids)})
    pq.write_table(t, path, row_group_size=row_group_size)


def test_sample_rows_maps_global_index_to_the_right_row(tmp_path):
    a, b = tmp_path / "test-0.parquet", tmp_path / "train-0.parquet"
    _write(a, [str(i) for i in range(7)], 3)
    _write(b, [str(i) for i in range(7, 20)], 4)
    rows = sample_rows([a, b], 20, seed=5)
    assert [r["global_index"] for r in rows] == list(range(20))
    assert all(r["id"] == str(r["global_index"]) for r in rows)
    assert {r["split"] for r in rows[:7]} == {"test"} and rows[7]["row"] == 0


def test_sample_rows_is_seeded(tmp_path):
    f = tmp_path / "train-0.parquet"
    _write(f, [str(i) for i in range(50)], 8)
    one = [r["id"] for r in sample_rows([f], 10, seed=1)]
    assert one == [r["id"] for r in sample_rows([f], 10, seed=1)]
    assert one != [r["id"] for r in sample_rows([f], 10, seed=2)]
    assert len(set(one)) == 10
