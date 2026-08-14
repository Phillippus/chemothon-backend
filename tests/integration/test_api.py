def test_health(client):
    test_client, _ = client
    resp = test_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_list_domains(client):
    test_client, _ = client
    resp = test_client.get("/domains")
    assert resp.status_code == 200
    codes = {d["code"] for d in resp.json()}
    assert {"BRS", "GYN"} <= codes


def test_list_domain_regimens(client):
    test_client, _ = client
    resp = test_client.get("/domains/BRS/regimens")
    assert resp.status_code == 200
    codes = {r["code"] for r in resp.json()}
    assert "folfox" in codes
    assert "flat-dex" in codes
    assert "tdm1" in codes
    assert "cbdca-paclitaxel" not in codes  # that one's under GYN


def test_list_domain_regimens_unknown_domain_404(client):
    test_client, _ = client
    resp = test_client.get("/domains/ZZZ/regimens")
    assert resp.status_code == 404


def test_drug_class_cross_cutting_filter(client):
    test_client, _ = client
    resp = test_client.get("/domains/BRS/regimens", params={"drug_class": "adc"})
    assert resp.status_code == 200
    codes = {r["code"] for r in resp.json()}
    assert codes == {"tdm1"}


def test_get_regimen_detail(client):
    test_client, _ = client
    resp = test_client.get("/regimens/1")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == "folfox"
    assert len(body["drugs"]) == 2
    assert body["citations"][0]["citation_text"].startswith("André")


def test_get_regimen_detail_404(client):
    test_client, _ = client
    resp = test_client.get("/regimens/9999")
    assert resp.status_code == 404


def test_calculate_bsa_regimen(client):
    test_client, _ = client
    resp = test_client.post("/regimens/1/calculate", json={"weight_kg": 70, "height_cm": 170})
    assert resp.status_code == 200
    body = resp.json()
    assert body["bsa_m2"] == 1.81
    oxaliplatin = next(d for d in body["drug_doses"] if d["drug_name"] == "oxaliplatin")
    assert oxaliplatin["computed_dose_mg"] == 181.0
    assert body["warnings"] == []  # status=reviewed


def test_calculate_bsa_regimen_missing_inputs_422(client):
    test_client, _ = client
    resp = test_client.post("/regimens/1/calculate", json={})
    assert resp.status_code == 422


def test_calculate_flat_regimen(client):
    test_client, _ = client
    resp = test_client.post("/regimens/2/calculate", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["drug_doses"][0]["computed_dose_mg"] == 8.0
    assert any("needs_verification" in w for w in body["warnings"])


def test_calculate_calvert_regimen_requires_crcl(client):
    test_client, _ = client
    resp = test_client.post("/regimens/3/calculate", json={"weight_kg": 70, "height_cm": 170})
    assert resp.status_code == 422  # carboplatin line needs crcl_ml_min


def test_calculate_calvert_regimen_full(client):
    test_client, _ = client
    resp = test_client.post(
        "/regimens/3/calculate",
        json={"weight_kg": 70, "height_cm": 170, "crcl_ml_min": 60, "target_auc": 5},
    )
    assert resp.status_code == 200
    body = resp.json()
    carbo = next(d for d in body["drug_doses"] if d["drug_name"] == "karboplatina")
    assert carbo["computed_dose_mg"] == 425.0
    paclitaxel = next(d for d in body["drug_doses"] if d["drug_name"] == "paklitaxel")
    assert paclitaxel["computed_dose_mg"] == round(175 * 1.81, 2)


def test_calculate_weight_based_adc_regimen(client):
    test_client, _ = client
    resp = test_client.post("/regimens/4/calculate", json={"weight_kg": 80})
    assert resp.status_code == 200
    body = resp.json()
    assert body["drug_doses"][0]["computed_dose_mg"] == round(3.6 * 80, 2)


def test_auth_required_for_write_endpoints(client):
    test_client, _ = client
    resp = test_client.put("/regimens/1", json={"name_sk": "FOLFOX renamed"})
    assert resp.status_code == 401


def test_update_regimen_with_auth_and_audit_trail(client):
    test_client, extras = client
    headers = {"Authorization": f"Bearer {extras['admin_token']}"}

    resp = test_client.put("/regimens/2", json={"cycle_length_days": 28}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["cycle_length_days"] == 28

    versions_resp = test_client.get("/regimens/2/versions")
    assert versions_resp.status_code == 200
    versions = versions_resp.json()
    assert len(versions) == 1
    assert versions[0]["action"] == "update"
    assert versions[0]["new_value"]["cycle_length_days"] == 28


def test_review_regimen_sets_status_reviewed(client):
    test_client, extras = client
    headers = {"Authorization": f"Bearer {extras['admin_token']}"}

    resp = test_client.post("/regimens/2/review", json={"reviewed_by": "Filip Kohutek"}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "reviewed"
    assert body["reviewed_by"] == "Filip Kohutek"

    calc_resp = test_client.post("/regimens/2/calculate", json={})
    assert calc_resp.json()["warnings"] == []  # no more needs_verification warning


def test_whoami_with_valid_token(client):
    test_client, extras = client
    headers = {"Authorization": f"Bearer {extras['admin_token']}"}
    resp = test_client.get("/auth/me", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["email"] == "admin@example.com"
    assert resp.json()["role"] == "admin"


def test_whoami_with_invalid_token_401(client):
    test_client, _ = client
    resp = test_client.get("/auth/me", headers={"Authorization": "Bearer garbage"})
    assert resp.status_code == 401


def test_issue_token_requires_admin(client):
    test_client, extras = client
    headers = {"Authorization": f"Bearer {extras['admin_token']}"}
    resp = test_client.post(
        "/auth/tokens",
        json={"name": "Dr. Novak", "email": "novak@example.com", "role": "clinician"},
        headers=headers,
    )
    assert resp.status_code == 201
    new_token = resp.json()["token"]

    # the newly issued clinician token authenticates but can't issue further tokens
    clinician_headers = {"Authorization": f"Bearer {new_token}"}
    whoami = test_client.get("/auth/me", headers=clinician_headers)
    assert whoami.json()["role"] == "clinician"

    forbidden = test_client.post(
        "/auth/tokens",
        json={"name": "X", "email": "x@example.com", "role": "clinician"},
        headers=clinician_headers,
    )
    assert forbidden.status_code == 403
