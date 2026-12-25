"""prices --refresh updates configured models from a mocked OpenRouter catalogue."""

from __future__ import annotations

import json
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest
import yaml

from token_offload.cli import main

PRICES_WITH_COMMENTS = """\
currency: USD
unit: per_1m_tokens
note: "Published cloud API pricing estimates."

models:
  DailyModel:
    input_per_million: 0.15
    output_per_million: 0.60
    provider: "Example cloud"
    source_url: "https://example.test/old"
    checked_date: "2026-01-01"
    # Corroboration: keep this comment for DailyModel
  UnusedModel:
    input_per_million: 9.99
    output_per_million: 8.88
    provider: "Keep me"
    source_url: "https://example.test/unused"
    checked_date: "2026-01-01"
    # Corroboration: keep this comment for UnusedModel
  CanonicalFoo:
    input_per_million: 1.00
    output_per_million: 2.00
    provider: "Alias target"
    source_url: "https://example.test/foo"
    checked_date: "2026-01-01"
    # Corroboration: keep this comment for CanonicalFoo

aliases:
  org/foo: CanonicalFoo
  Org/DailyModel: DailyModel

local_prefixes:
  - "ollama/"
  - "local/"
"""


def _write_config(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")


def _catalogue(entries: list[dict[str, object]]) -> dict[str, object]:
    return {"data": entries}


class _FakeResponse:
    def __init__(
        self,
        payload: object,
        status: int = 200,
        url: str = "https://openrouter.ai/api/v1/models",
    ) -> None:
        if isinstance(payload, (bytes, bytearray)):
            self._body = bytes(payload)
        else:
            self._body = json.dumps(payload).encode("utf-8")
        self.status = status
        self._url = url

    def geturl(self) -> str:
        return self._url

    def read(self, amt: int = -1) -> bytes:
        if amt is None or amt < 0:
            return self._body
        return self._body[:amt]

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _patch_urlopen(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    monkeypatch.setattr("urllib.request.urlopen", handler)


def _run_refresh(
    config_path: Path,
    prices_path: Path,
    extra: list[str] | None = None,
) -> int:
    args = [
        "prices",
        "--refresh",
        "--config",
        str(config_path),
        "--prices",
        str(prices_path),
    ]
    if extra:
        args.extend(extra)
    return main(args)


def test_prices_without_refresh_exits_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["prices"])
    captured = capsys.readouterr()
    assert code != 0
    assert captured.err or captured.out
    assert "Traceback" not in captured.err


def test_refresh_updates_configured_models_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(
        config_path,
        "tiers:\n  daily: DailyModel\n  heavy: CanonicalFoo\n  prose: BrandNewModel\n",
    )
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    payload = _catalogue(
        [
            {
                "id": "org/dailymodel",
                "name": "Daily Model",
                "pricing": {"prompt": "0.0000003", "completion": "0.0000006"},
            },
            {
                "id": "org/foo",
                "name": "Foo",
                "pricing": {"prompt": "0.0000015", "completion": "0.000002"},
            },
            {
                "id": "vendor/brandnewmodel",
                "name": "BrandNewModel",
                "pricing": {"prompt": "0.0000004", "completion": "0.0000008"},
            },
            {
                "id": "other/unusedmodel",
                "name": "UnusedModel",
                "pricing": {"prompt": "0.000009", "completion": "0.000009"},
            },
        ]
    )

    def handler(request, timeout=None):  # noqa: ANN001
        url = request.full_url if hasattr(request, "full_url") else str(request)
        assert "https://openrouter.ai/api/v1/models" in url
        assert timeout is not None
        return _FakeResponse(payload)

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    data = yaml.safe_load(prices_path.read_text(encoding="utf-8"))
    today = date.today().isoformat()

    assert data["models"]["DailyModel"]["input_per_million"] == 0.3
    assert data["models"]["DailyModel"]["output_per_million"] == 0.6
    assert data["models"]["DailyModel"]["source_url"] == "https://openrouter.ai/api/v1/models"
    assert data["models"]["DailyModel"]["checked_date"] == today
    assert data["models"]["DailyModel"]["provider"] == "Example cloud"

    # Alias: configured CanonicalFoo matches OpenRouter org/foo via prices.yaml aliases.
    assert data["models"]["CanonicalFoo"]["input_per_million"] == 1.5
    assert data["models"]["CanonicalFoo"]["output_per_million"] == 2.0
    assert data["models"]["CanonicalFoo"]["checked_date"] == today

    assert "BrandNewModel" in data["models"]
    assert data["models"]["BrandNewModel"]["input_per_million"] == 0.4
    assert data["models"]["BrandNewModel"]["output_per_million"] == 0.8
    assert data["models"]["BrandNewModel"]["source_url"] == "https://openrouter.ai/api/v1/models"
    assert data["models"]["BrandNewModel"]["checked_date"] == today

    unused = data["models"]["UnusedModel"]
    assert unused["input_per_million"] == 9.99
    assert unused["output_per_million"] == 8.88
    assert unused["checked_date"] == "2026-01-01"
    assert unused["source_url"] == "https://example.test/unused"

    text = prices_path.read_text(encoding="utf-8")
    assert "# Corroboration: keep this comment for DailyModel" in text
    assert "# Corroboration: keep this comment for UnusedModel" in text
    assert "# Corroboration: keep this comment for CanonicalFoo" in text
    assert "local_prefixes:" in text
    assert "DailyModel" in captured.out


def test_refresh_warns_for_unmatched_and_leaves_them_untouched(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(
        config_path,
        "tiers:\n  daily: DailyModel\n  prose: MissingFromCatalogue\n",
    )
    original = PRICES_WITH_COMMENTS.replace(
        "  UnusedModel:",
        "  MissingFromCatalogue:\n"
        "    input_per_million: 3.33\n"
        "    output_per_million: 4.44\n"
        "    provider: \"Local leftover\"\n"
        "    source_url: \"https://example.test/missing\"\n"
        "    checked_date: \"2026-02-02\"\n"
        "  UnusedModel:",
    )
    prices_path.write_text(original, encoding="utf-8")
    payload = _catalogue(
        [
            {
                "id": "org/dailymodel",
                "name": "DailyModel",
                "pricing": {"prompt": "0.0000001", "completion": "0.0000002"},
            }
        ]
    )

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        return _FakeResponse(payload)

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    combined = captured.out + captured.err
    assert "MissingFromCatalogue" in combined
    assert "warn" in combined.lower() or "unmatched" in combined.lower()
    data = yaml.safe_load(prices_path.read_text(encoding="utf-8"))
    assert data["models"]["MissingFromCatalogue"]["input_per_million"] == 3.33
    assert data["models"]["MissingFromCatalogue"]["checked_date"] == "2026-02-02"
    assert data["models"]["DailyModel"]["input_per_million"] == 0.1


@pytest.mark.parametrize(
    "pricing",
    [
        {"prompt": "-1", "completion": "0.000001"},
        {"prompt": "0.000001", "completion": "-1"},
        {"prompt": "not-a-number", "completion": "0.000001"},
        {"prompt": "0.000001"},
        {},
    ],
)
def test_invalid_prices_are_treated_as_unmatched(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pricing: dict[str, str],
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(config_path, "tiers:\n  daily: DailyModel\n")
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    payload = _catalogue(
        [
            {
                "id": "org/dailymodel",
                "name": "DailyModel",
                "pricing": pricing,
            }
        ]
    )

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        return _FakeResponse(payload)

    _patch_urlopen(monkeypatch, handler)
    before = prices_path.read_text(encoding="utf-8")
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code == 0
    combined = captured.out + captured.err
    assert "DailyModel" in combined
    data = yaml.safe_load(prices_path.read_text(encoding="utf-8"))
    assert data["models"]["DailyModel"]["input_per_million"] == 0.15
    assert data["models"]["DailyModel"]["checked_date"] == "2026-01-01"
    # File may be rewritten identically; prices for the unmatched model stay the same.
    assert "DailyModel" in before


@pytest.mark.parametrize(
    "error",
    [
        HTTPError(
            "https://openrouter.ai/api/v1/models",
            500,
            "server error",
            hdrs=None,  # type: ignore[arg-type]
            fp=BytesIO(b"boom"),
        ),
        URLError("offline"),
    ],
)
def test_network_errors_do_not_modify_prices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(config_path, "tiers:\n  daily: DailyModel\n")
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    before = prices_path.read_bytes()

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        raise error

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code != 0
    assert captured.err
    assert "Traceback" not in captured.err
    assert prices_path.read_bytes() == before


def test_invalid_json_does_not_modify_prices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(config_path, "tiers:\n  daily: DailyModel\n")
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    before = prices_path.read_bytes()

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        return _FakeResponse(b"not-json{")

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code != 0
    assert captured.err
    assert "Traceback" not in captured.err
    assert prices_path.read_bytes() == before


def test_unexpected_json_shape_does_not_modify_prices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(config_path, "tiers:\n  daily: DailyModel\n")
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    before = prices_path.read_bytes()

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        return _FakeResponse(["not", "an", "object"])

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code != 0
    assert captured.err
    assert prices_path.read_bytes() == before


def test_alias_configured_name_updates_canonical_entry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(config_path, "tiers:\n  daily: org/foo\n")
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    payload = _catalogue(
        [
            {
                "id": "org/foo",
                "name": "Foo",
                "pricing": {"prompt": "0.0000007", "completion": "0.0000009"},
            }
        ]
    )

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        return _FakeResponse(payload)

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    assert code == 0
    data = yaml.safe_load(prices_path.read_text(encoding="utf-8"))
    assert data["models"]["CanonicalFoo"]["input_per_million"] == 0.7
    assert data["models"]["CanonicalFoo"]["output_per_million"] == 0.9
    assert "org/foo" not in data["models"]
    text = prices_path.read_text(encoding="utf-8")
    assert "# Corroboration: keep this comment for CanonicalFoo" in text


def test_oversized_response_is_rejected_without_modifying_prices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from token_offload import prices_refresh

    monkeypatch.setattr(prices_refresh, "MAX_RESPONSE_BYTES", 64)
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(config_path, "tiers:\n  daily: DailyModel\n")
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    before = prices_path.read_bytes()

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        return _FakeResponse(b"{" + b" " * 100 + b"}")

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code != 0
    assert "maximum size" in captured.err
    assert prices_path.read_bytes() == before


def test_non_https_redirect_is_rejected_without_modifying_prices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path = tmp_path / "config.yaml"
    prices_path = tmp_path / "prices.yaml"
    _write_config(config_path, "tiers:\n  daily: DailyModel\n")
    prices_path.write_text(PRICES_WITH_COMMENTS, encoding="utf-8")
    before = prices_path.read_bytes()
    payload = _catalogue(
        [
            {
                "id": "DailyModel",
                "pricing": {"prompt": "0.000001", "completion": "0.000002"},
            }
        ]
    )

    def handler(request, timeout=None):  # noqa: ANN001, ARG001
        return _FakeResponse(payload, url="http://insecure.example/models")

    _patch_urlopen(monkeypatch, handler)
    code = _run_refresh(config_path, prices_path)
    captured = capsys.readouterr()
    assert code != 0
    assert "non-https" in captured.err
    assert prices_path.read_bytes() == before


def test_non_https_initial_url_is_rejected() -> None:
    from token_offload.prices_refresh import PriceRefreshError, fetch_openrouter_models

    with pytest.raises(PriceRefreshError, match="must use https"):
        fetch_openrouter_models(url="http://openrouter.ai/api/v1/models")
