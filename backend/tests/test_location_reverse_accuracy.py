"""
Targeted tests for current-location reverse-geocoding accuracy enhancements:
1. Respects both GOOGLE_MAPS_SERVER_API_KEY and GOOGLE_MAPS_API_KEY (ignoring placeholders).
2. Normalizes Indian OSM address fields (neighbourhood, suburb, residential, city_district, town, state_district).
3. Fails over cleanly to Photon & BigDataCloud when Nominatim returns HTTP 429/503 or omits locality/postal_code.
4. Never fakes distant cities when all HTTP providers fail outside >3 km gazetteer hubs.
"""

from unittest.mock import MagicMock, patch

from backend.app.services import location_service


def _clear_geo_cache():
    location_service._GEO_CACHE.clear()


def test_google_server_api_key_resolution(monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_SERVER_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    assert location_service._get_google_maps_api_key() == ""

    monkeypatch.setenv("GOOGLE_MAPS_SERVER_API_KEY", "your_google_maps_server_key_here")
    assert location_service._get_google_maps_api_key() == ""

    monkeypatch.setenv("GOOGLE_MAPS_SERVER_API_KEY", "test-google-key-valid-123")
    assert location_service._get_google_maps_api_key() == "test-google-key-valid-123"
    assert location_service._should_use_google("test-google-key-valid-123") is True


def test_indian_nominatim_address_normalization():
    norm = location_service._normalize_nominatim_address(
        {
            "road": "OMR Kelambakkam Road",
            "residential": "Kelambakkam",
            "county": "Tiruporur",
            "state_district": "Chengalpattu District",
            "state": "Tamil Nadu",
            "postcode": "603103",
            "country": "India",
        },
        display_name="OMR Kelambakkam Road, Kelambakkam, Tiruporur, Chengalpattu District, Tamil Nadu, 603103, India",
    )
    assert norm["locality"] == "Kelambakkam"
    assert norm["city"] == "Tiruporur"
    assert norm["district"] == "Chengalpattu District"
    assert norm["postal_code"] == "603103"


def test_reverse_geocode_falls_back_to_bigdatacloud_when_nominatim_rate_limited(monkeypatch):
    _clear_geo_cache()
    monkeypatch.delenv("GOOGLE_MAPS_SERVER_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)

    def fake_get(url, *args, **kwargs):
        resp = MagicMock()
        if "nominatim" in url:
            resp.ok = False
            resp.status_code = 429
            return resp
        if "photon" in url:
            resp.ok = False
            resp.status_code = 503
            return resp
        if "bigdatacloud" in url:
            resp.ok = True
            resp.status_code = 200
            resp.json.return_value = {
                "locality": "Madhapur",
                "city": "Hyderabad",
                "principalSubdivision": "Telangana",
                "postcode": "500081",
                "countryName": "India",
                "localityInfo": {
                    "administrative": [
                        {"name": "Rangareddy District", "description": "district in Telangana"}
                    ]
                },
            }
            return resp
        resp.ok = False
        resp.status_code = 404
        return resp

    with patch("backend.app.services.location_service.requests.get", side_effect=fake_get):
        res = location_service.reverse_geocode(17.4485, 78.3908)

    assert res["success"] is True
    assert res["provider"] == "bigdatacloud"
    assert res["locality"] == "Madhapur"
    assert res["city"] == "Hyderabad"
    assert res["state"] == "Telangana"
    assert res["postal_code"] == "500081"


def test_reverse_geocode_enriches_sparse_nominatim_from_photon(monkeypatch):
    _clear_geo_cache()
    monkeypatch.delenv("GOOGLE_MAPS_SERVER_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)

    def fake_get(url, *args, **kwargs):
        resp = MagicMock()
        if "nominatim" in url:
            resp.ok = True
            resp.status_code = 200
            resp.json.return_value = {
                "display_name": "Kukatpally, Telangana, India",
                "address": {
                    "state_district": "Medchal-Malkajgiri District",
                    "state": "Telangana",
                    "country": "India",
                },
            }
            return resp
        if "photon" in url:
            resp.ok = True
            resp.status_code = 200
            resp.json.return_value = {
                "features": [
                    {
                        "properties": {
                            "district": "Kukatpally",
                            "city": "Hyderabad",
                            "postcode": "500072",
                            "state": "Telangana",
                            "country": "India",
                        }
                    }
                ]
            }
            return resp
        resp.ok = False
        return resp

    with patch("backend.app.services.location_service.requests.get", side_effect=fake_get):
        res = location_service.reverse_geocode(17.4948, 78.3996)

    assert res["success"] is True
    assert res["postal_code"] == "500072"
    assert res["locality"] == "Kukatpally"
    assert res["state"] == "Telangana"


def test_reverse_geocode_never_fakes_city_when_all_providers_fail(monkeypatch):
    _clear_geo_cache()
    monkeypatch.delenv("GOOGLE_MAPS_SERVER_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)

    mock_fail = MagicMock()
    mock_fail.ok = False
    mock_fail.status_code = 503

    with patch("backend.app.services.location_service.requests.get", return_value=mock_fail):
        res = location_service.reverse_geocode(15.1234, 79.5678)

    assert res["success"] is False
    assert res["error_code"] == "REVERSE_GEOCODING_FAILED"
    assert abs(res["latitude"] - 15.1234) < 0.0001
    assert abs(res["longitude"] - 79.5678) < 0.0001
