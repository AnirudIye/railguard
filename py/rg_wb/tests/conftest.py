from collections.abc import Callable, Iterator

import pytest
from sqlalchemy.orm import Session

from rg_common.inventory import Level, Model, ModelVersion, Status, make_engine


@pytest.fixture
def session(db_url: str) -> Iterator[Session]:
    engine = make_engine(db_url)
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def version_in(session: Session) -> Callable[[Status], ModelVersion]:
    def make(status: Status) -> ModelVersion:
        model = Model(
            name="fraud_gbm",
            purpose="test",
            owner="anirud.dev",
            materiality=Level.HIGH,
            complexity=Level.HIGH,
            risk_tier=1,
        )
        session.add(model)
        session.flush()
        version = ModelVersion(
            model_id=model.id,
            version=1,
            status=status,
            artifact_uri="s3://railguard/models/fraud_gbm/1/model.onnx",
            artifact_sha256="0" * 64,
            meta={},
            feature_spec_version="1",
            developer="anirud.dev",
            git_commit="abc1234",
            dataset_sha256="1" * 64,
        )
        session.add(version)
        session.commit()
        return version

    return make
