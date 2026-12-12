"""Fixtures compartidas y aislamiento offline para pruebas unitarias."""

from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

import pandas as pd
import pytest
import requests

from usgs_etl.transform import clean_events, flatten_features


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Impide cualquier llamada HTTP real durante la ejecucion de pytest."""

    def _disabled_request(*args: object, **kwargs: object) -> object:
        raise RuntimeError("Red deshabilitada en tests")

    monkeypatch.setattr(requests.sessions.Session, "request", _disabled_request)


@pytest.fixture
def fixed_now() -> datetime:
    """Timestamp UTC fijo para pruebas deterministicas."""
    return datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def make_response():
    """Factory de respuestas HTTP simuladas compatibles con requests.Response."""

    def _factory(
        status_code: int = 200,
        json_data: Any = None,
        json_exc: Exception | None = None,
        text: str = "",
    ) -> Mock:
        response = Mock()
        response.status_code = status_code
        response.text = text
        if json_exc is not None:
            response.json.side_effect = json_exc
        else:
            response.json.return_value = json_data
        return response

    return _factory


def build_sample_geojson() -> dict[str, Any]:
    """Construye un FeatureCollection realista de ejemplo para pruebas offline."""
    t_base = int(datetime(2026, 12, 10, 15, 0, 0, tzinfo=UTC).timestamp() * 1000)
    t_prev = int(datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC).timestamp() * 1000)
    return {
        "type": "FeatureCollection",
        "metadata": {"count": 4, "title": "USGS Test Feed"},
        "features": [
            {
                "type": "Feature",
                "id": "us7000cl01",
                "properties": {
                    "mag": 7.1,
                    "magType": "mww",
                    "place": "45 km al O de Valparaíso, Chile",
                    "time": t_base,
                    "updated": t_base + 60_000,
                    "status": "reviewed",
                    "tsunami": 1,
                    "sig": 820,
                    "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000cl01",
                },
                "geometry": {"type": "Point", "coordinates": [-71.8, -33.0, 28.5]},
            },
            {
                "type": "Feature",
                "id": "us7000cl02",
                "properties": {
                    "mag": 5.6,
                    "magType": "mb",
                    "place": "20 km al NE de Calama, Chile",
                    "time": t_base - 3_600_000,
                    "updated": t_base - 3_500_000,
                    "status": "reviewed",
                    "tsunami": 0,
                    "sig": 480,
                    "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000cl02",
                },
                "geometry": {"type": "Point", "coordinates": [-68.8, -22.3, 120.0]},
            },
            {
                "type": "Feature",
                "id": "us7000cl03",
                "properties": {
                    "mag": 4.2,
                    "magType": "ml",
                    "place": "15 km al S de Concepción, Chile",
                    "time": t_prev,
                    "updated": t_prev + 30_000,
                    "status": "automatic",
                    "tsunami": 0,
                    "sig": 270,
                    "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000cl03",
                },
                "geometry": {"type": "Point", "coordinates": [-73.1, -36.9, 320.0]},
            },
            {
                "type": "Feature",
                "id": "us7000cl04",
                "properties": {
                    "mag": 2.5,
                    "magType": "ml",
                    "place": "10 km al E de Santiago, Chile",
                    "time": t_prev - 7_200_000,
                    "updated": t_prev - 7_100_000,
                    "status": "automatic",
                    "tsunami": 0,
                    "sig": 96,
                    "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000cl04",
                },
                "geometry": {"type": "Point", "coordinates": [-70.5, -33.4, 45.0]},
            },
        ],
    }


@pytest.fixture
def sample_geojson() -> dict[str, Any]:
    """Fixture de GeoJSON realista con multiples magnitudes y profundidades."""
    return build_sample_geojson()


@pytest.fixture
def clean_sample_df(sample_geojson: dict[str, Any]) -> pd.DataFrame:
    """DataFrame limpio listo para pruebas de carga y reporte."""
    raw_df = flatten_features(sample_geojson["features"])
    clean_df, _ = clean_events(raw_df)
    return clean_df
