import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.domain.models import (
    Domain,
    Drug,
    DoseUnitType,
    DrugClass,
    Regimen,
    RegimenCitation,
    RegimenDrug,
    RegimenPremedication,
    RegimenStatus,
    User,
    UserRole,
    ApiToken,
)
from app.auth.security import hash_token
from app.main import app


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    brs = Domain(code="BRS", name_sk="Prsnik", name_en="Breast")
    gyn = Domain(code="GYN", name_sk="Gynekologia", name_en="Gynecologic")
    session.add_all([brs, gyn])

    oxaliplatin = Drug(inn_name="oxaliplatin", name_sk="oxaliplatin", drug_class=None)
    leukovorin = Drug(inn_name="leukovorin", name_sk="leukovorin", drug_class=None)
    dexamethasone = Drug(inn_name="dexamethasone", name_sk="dexametazon", drug_class=DrugClass.SUPPORTIVE)
    carboplatin = Drug(inn_name="carboplatin", name_sk="karboplatina", drug_class=None)
    paclitaxel = Drug(inn_name="paclitaxel", name_sk="paklitaxel", drug_class=None)
    tdm1 = Drug(inn_name="trastuzumab emtansine", name_sk="trastuzumab emtansín", drug_class=DrugClass.ADC)

    folfox = Regimen(
        code="folfox",
        name_sk="FOLFOX",
        primary_domain=brs,  # domain choice irrelevant to the test
        cycle_length_days=14,
        status=RegimenStatus.REVIEWED,
        source_file="FOLFOX.json",
        drugs=[
            RegimenDrug(drug=oxaliplatin, sequence_order=1, dose_value=100, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        day_pattern="D1", instruction_sk="v 500ml 5%GLC iv"),
            RegimenDrug(drug=leukovorin, sequence_order=2, dose_value=400, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        day_pattern="D1", instruction_sk="v 500ml FR iv"),
        ],
        premedications=[RegimenPremedication(note_sk="Dexametazon 8mg iv")],
        citations=[RegimenCitation(citation_text="André T et al. NEJM 2004 (MOSAIC)")],
    )

    flat_regimen = Regimen(
        code="flat-dex",
        name_sk="Dexametazon flat",
        primary_domain=brs,
        cycle_length_days=21,
        status=RegimenStatus.NEEDS_VERIFICATION,
        drugs=[
            RegimenDrug(drug=dexamethasone, sequence_order=1, dose_value=8, dose_unit_type=DoseUnitType.FLAT_MG,
                        day_pattern="D1", instruction_sk="p.o."),
        ],
    )

    cbdca_regimen = Regimen(
        code="cbdca-paclitaxel",
        name_sk="CBDCA + Paclitaxel",
        primary_domain=gyn,
        cycle_length_days=21,
        status=RegimenStatus.NEEDS_VERIFICATION,
        drugs=[
            RegimenDrug(drug=carboplatin, sequence_order=0, dose_value=None, dose_unit_type=DoseUnitType.AUC_CALVERT,
                        day_pattern="D1", instruction_sk="v 500ml FR i.v."),
            RegimenDrug(drug=paclitaxel, sequence_order=1, dose_value=175, dose_unit_type=DoseUnitType.BSA_MG_M2,
                        day_pattern="D1", instruction_sk="v 500ml FR i.v./3h"),
        ],
    )

    adc_regimen = Regimen(
        code="tdm1",
        name_sk="TDM1",
        primary_domain=brs,
        cycle_length_days=21,
        status=RegimenStatus.REVIEWED,
        drugs=[
            RegimenDrug(drug=tdm1, sequence_order=1, dose_value=3.6, dose_unit_type=DoseUnitType.WEIGHT_MG_KG,
                        day_pattern="D1", instruction_sk="v 250ml FR i.v."),
        ],
    )

    session.add_all([folfox, flat_regimen, cbdca_regimen, adc_regimen])

    admin_user = User(name="Admin", email="admin@example.com", role=UserRole.ADMIN)
    session.add(admin_user)
    session.flush()
    admin_token_plain = "test-admin-token"
    session.add(ApiToken(user_id=admin_user.id, token_hash=hash_token(admin_token_plain)))
    session.commit()

    yield session, {"admin_token": admin_token_plain}
    session.close()


@pytest.fixture()
def client(db_session):
    from fastapi.testclient import TestClient

    session, extras = db_session

    def _get_db_override():
        yield session

    app.dependency_overrides[get_db] = _get_db_override
    with TestClient(app) as test_client:
        yield test_client, extras
    app.dependency_overrides.clear()
