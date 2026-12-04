import pytest

from rg_common.settings import Settings
from rg_wb.identity import IdentityError, refuse_developer, resolve


@pytest.mark.parametrize("given", ["Anirud.Dev", " anirud.dev", "anirud.dev ", "someone", None])
def test_identity_must_match_exactly(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, given: str | None
) -> None:
    monkeypatch.delenv("RG_IDENTITY", raising=False)
    with pytest.raises(IdentityError):
        resolve(given, settings)


def test_valid_identities_resolve(settings: Settings) -> None:
    assert resolve("anirud.dev", settings) == "anirud.dev"
    assert resolve("anirud.validator", settings) == "anirud.validator"


def test_rg_identity_is_the_fallback_and_as_wins(settings: Settings) -> None:
    s = settings.model_copy(update={"rg_identity": "anirud.validator"})
    assert resolve(None, s) == "anirud.validator"
    assert resolve("anirud.dev", s) == "anirud.dev"


def test_developer_is_refused(settings: Settings) -> None:
    with pytest.raises(IdentityError, match="approve.*anirud.dev.*spec 10.1"):
        refuse_developer("anirud.dev", "anirud.dev", "approve")


def test_other_actor_is_not_refused() -> None:
    refuse_developer("anirud.validator", "anirud.dev", "approve")
