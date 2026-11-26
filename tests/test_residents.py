import zipfile
from dataclasses import dataclass

import numpy as np
import pytest

from dynacity.residents import street_groups, street_view

CRS = "EPSG:32636"
X0, Y0 = 732000.0, 3750000.0


@dataclass
class Roads:
    """The parts of a TrafficModel that streets and residents read."""

    geometry: list
    name: list
    highway: list
    crs: str = CRS

    def __len__(self) -> int:
        return len(self.geometry)


def line(x: float, y: float, length: float = 200.0) -> list[tuple[float, float]]:
    return [(X0 + x, Y0 + y), (X0 + x + length, Y0 + y)]


@pytest.fixture
def roads() -> Roads:
    return Roads(
        geometry=[line(0, 0), line(200, 0), line(0, 20),            # a divided street: two carriageways 20 m apart
                  line(0, 1000), line(0, 2000), line(0, -500), line(0, 600)],
        name=["Hamra", "Hamra", "Hamra", "Hamra", "Charles Helou", "", "Bliss"],
        highway=["tertiary", "tertiary", "tertiary", "tertiary", "trunk", "residential", "residential"],
    )


def test_streets_join_same_name_sections_that_touch_or_run_side_by_side(roads):
    # The far Hamra is another street of that name; highways and unnamed sections are never streets.
    assert street_groups(roads) == [[0, 1, 2], [3], [6]]


def write_population(path, people: np.ndarray, cell: float = 30.0) -> None:
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin

    rows, cols = people.shape
    with rasterio.open(path, "w", driver="GTiff", width=cols, height=rows, count=1, dtype="float64", crs=CRS,
                       transform=from_origin(X0 - 300, Y0 + 300, cell, cell), nodata=np.nan) as dst:
        dst.write(people, 1)


def test_residents_count_once_per_street_and_density_per_hectare(roads, tmp_path):
    # 10 people in every 30 m cell around the origin; nodata elsewhere.
    people = np.full((80, 40), np.nan)
    people[:21, :] = 10.0                                   # y from Y0 - 330 up to Y0 + 300
    tif = tmp_path / "pop.tif"
    write_population(tif, people)
    archive = tmp_path / "pop.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.write(tif, "lbn_general_2020.tif")

    view = street_view(roads, archive)
    hamra, far, bliss = view["streets"]
    assert view["street"] == [0, 0, 0, 1, -1, -1, 2]
    assert [s["name"] for s in view["streets"]] == ["Hamra", "Hamra", "Bliss"]
    # Cell centres within 100 m of either carriageway, counted once: up to 116 m north of the
    # southern line and 100 m south of it, so 7 rows, over the 400 m length: 20 columns, less the
    # corners the rounded ends leave out.
    assert 10 * 7 * 16 < hamra["residents"] < 10 * 7 * 20
    assert hamra["per_ha"] == pytest.approx(10 / 0.09, rel=0.15)   # 10 people per 0.09 ha cell
    assert far["residents"] == bliss["residents"] == 0
    assert view["residents"]["radius_m"] == 100.0
    assert street_view(roads, tif)["streets"][0]["residents"] == hamra["residents"], "the tif reads as the zip"
    assert "residents" not in street_view(roads)
