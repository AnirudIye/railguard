"""Who is acting (spec 10.1). Names must match the configured identities exactly."""

from rg_common.settings import Settings


class IdentityError(Exception):
    pass


def resolve(as_: str | None, settings: Settings) -> str:
    actor = as_ if as_ is not None else settings.rg_identity
    known = {settings.rg_developer_identity, settings.rg_validator_identity}
    if actor not in known:
        raise IdentityError(f"unknown identity {actor!r}; expected one of {sorted(known)}")
    return actor


def refuse_developer(actor: str, developer: str, action: str, *, what: str = "validation") -> None:
    if actor == developer:
        raise IdentityError(
            f"cannot {action}: {actor} developed this version; "
            f"{what} must be independent (spec 10.1)"
        )
