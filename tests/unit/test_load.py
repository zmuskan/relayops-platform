from dataclasses import fields
from typing import get_args, get_type_hints

from relayops.data.fixtures import Dataset
from relayops.data.load import copy_columns
from relayops.db import tables


def test_copy_columns_follow_dataclass_field_order() -> None:
    hints = get_type_hints(Dataset)

    for table_name, hint in hints.items():
        record_type = get_args(hint)[0]
        columns = copy_columns(record_type)

        assert columns == [f.name for f in fields(record_type)]
        assert sorted(columns) == sorted(c.name for c in tables.metadata.tables[table_name].columns)
