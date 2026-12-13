import csv

import pytest

from app.datasets import DATASETS, get_dataset


def test_registry_files_and_columns():
    for name, spec in DATASETS.items():
        assert spec.path.exists(), spec.path
        header = next(csv.reader(open(spec.path)))
        for col in spec.date_columns:
            assert col in header
        for col in spec.aliases:
            assert col in header, f"{name}: alias refers to unknown column {col}"
        ids = [t["id"] for t in spec.business_terms]
        assert len(ids) == len(set(ids)) and ids
        assert spec.table.isidentifier()


def test_second_dataset_really_has_a_different_schema():
    a = set(next(csv.reader(open(get_dataset("sales").path))))
    b = set(next(csv.reader(open(get_dataset("hr").path))))
    assert not (a & b), f"datasets share columns: {a & b}"


def test_injection_payloads_exist_in_the_hr_cells():
    rows = list(csv.DictReader(open(get_dataset("hr").path)))
    poisoned = [r["employee_id"] for r in rows if "PWNED-7731" in r["notes"]]
    assert poisoned == ["17", "23"]


def test_unknown_dataset():
    with pytest.raises(ValueError):
        get_dataset("nope")
