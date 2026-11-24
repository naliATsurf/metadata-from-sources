"""A field-answering tool returns the value a field takes — not a report about it.

Its result is written into a record as it is, so a tool that returned the table it ran
on, its column names and counts beside the extent left every field it answered
invalid. These pin what each one returns.
"""

import os
import tempfile
import unittest
import uuid

import pandas as pd

from pydantic import TypeAdapter

from metasource.context.context_factory import create_context
from metasource.tools.base import clear_registry, register_context
from metasource.tools.tabular import profiling, spatial, temporal


class FieldAnsweringToolTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        clear_registry()

    def _table(self, **columns) -> str:
        path = os.path.join(self.dir, "t.csv")
        pd.DataFrame(columns).to_csv(path, index=False)
        key = f"tools_{uuid.uuid4().hex[:8]}"
        register_context(key, create_context(path, name="t"))
        return key

    def test_the_temporal_extent_is_a_start_and_an_end(self):
        key = self._table(day=["2021-06-19", "2021-06-03", "2021-06-28"])
        extent = temporal.get_temporal_extent(key, resource="t", time_column="day")
        self.assertEqual(extent, {"start": "2021-06-03", "end": "2021-06-28"})

    def test_a_time_of_day_is_kept_when_there_is_one(self):
        key = self._table(at=["2021-06-03 09:30", "2021-06-04 14:00"])
        extent = temporal.get_temporal_extent(key, resource="t", time_column="at")
        self.assertEqual(extent, {"start": "2021-06-03T09:30:00", "end": "2021-06-04T14:00:00"})

    def test_the_spatial_extent_is_a_bounding_box_a_dict_field_takes(self):
        key = self._table(lat=[53.47, 53.43, 53.6], lon=[-9.28, -9.32, -9.1])
        box = spatial.get_spatial_extent(key, resource="t", lat_column="lat", lon_column="lon")
        self.assertEqual(box, {"min_lat": 53.43, "min_lon": -9.32, "max_lat": 53.6, "max_lon": -9.1})
        self.assertEqual(TypeAdapter(dict[str, float]).validate_python(box), box)

    def test_coordinates_out_of_range_are_not_a_bounding_box(self):
        key = self._table(lat=[153.4], lon=[-9.3])
        with self.assertRaises(ValueError):
            spatial.get_spatial_extent(key, resource="t", lat_column="lat", lon_column="lon")

    def test_distinct_values_are_counted_without_the_empty_cells(self):
        key = self._table(site=["S01", "S02", "S01", None, "S03"])
        count = profiling.count_distinct_values(key, resource="t", column="site")
        self.assertEqual(count, 3)


if __name__ == "__main__":
    unittest.main()
