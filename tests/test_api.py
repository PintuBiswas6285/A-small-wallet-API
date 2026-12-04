from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import create_app


def make_client(tmp_path):
    return TestClient(create_app(tmp_path / "wallet.sqlite3"))


def create_account(client, owner):
    response = client.post("/accounts", json={"owner": owner})
    assert response.status_code == 201
    return response.json()["account_id"]


def test_transfer_moves_funds_between_accounts(tmp_path):
    with make_client(tmp_path) as client:
        source = create_account(client, "Alice")
        destination = create_account(client, "Bob")
        client.post(
            f"/accounts/{source}/deposit", json={"amount_paise": 1000}
        ).raise_for_status()

        response = client.post(
            "/transfers",
            json={
                "from_account_id": source,
                "to_account_id": destination,
                "amount_paise": 350,
            },
        )

        assert response.status_code == 200
        assert client.get(f"/accounts/{source}/balance").json()["balance_paise"] == 650
        assert (
            client.get(f"/accounts/{destination}/balance").json()["balance_paise"]
            == 350
        )


def test_transfer_with_insufficient_funds_is_refused_without_balance_change(
    tmp_path,
):
    with make_client(tmp_path) as client:
        source = create_account(client, "Alice")
        destination = create_account(client, "Bob")
        client.post(
            f"/accounts/{source}/deposit", json={"amount_paise": 100}
        ).raise_for_status()

        response = client.post(
            "/transfers",
            json={
                "from_account_id": source,
                "to_account_id": destination,
                "amount_paise": 101,
            },
        )

        assert response.status_code == 409
        assert response.json()["detail"] == (
            f"Insufficient funds in account {source}: "
            "available 100 paise, requested 101 paise"
        )
        assert client.get(f"/accounts/{source}/balance").json()["balance_paise"] == 100
        assert client.get(f"/accounts/{destination}/balance").json()["balance_paise"] == 0


def test_idempotency_key_replays_transfer_and_rejects_different_request(tmp_path):
    with make_client(tmp_path) as client:
        source = create_account(client, "Alice")
        destination = create_account(client, "Bob")
        client.post(
            f"/accounts/{source}/deposit", json={"amount_paise": 500}
        ).raise_for_status()
        payload = {
            "from_account_id": source,
            "to_account_id": destination,
            "amount_paise": 125,
        }

        first = client.post(
            "/transfers", json=payload, headers={"Idempotency-Key": "transfer-1"}
        )
        replay = client.post(
            "/transfers", json=payload, headers={"Idempotency-Key": "transfer-1"}
        )
        conflict = client.post(
            "/transfers",
            json={**payload, "amount_paise": 126},
            headers={"Idempotency-Key": "transfer-1"},
        )

        assert first.status_code == 200
        assert replay.json() == first.json()
        assert conflict.status_code == 409
        assert client.get(f"/accounts/{source}/balance").json()["balance_paise"] == 375
        assert (
            client.get(f"/accounts/{destination}/balance").json()["balance_paise"]
            == 125
        )


def test_concurrent_transfers_do_not_overspend_or_lose_money(tmp_path):
    with make_client(tmp_path) as client:
        source = create_account(client, "Alice")
        first_destination = create_account(client, "Bob")
        second_destination = create_account(client, "Carol")
        client.post(
            f"/accounts/{source}/deposit", json={"amount_paise": 100}
        ).raise_for_status()

    app = create_app(tmp_path / "wallet.sqlite3")

    def transfer_to(destination):
        with TestClient(app) as client:
            return client.post(
                "/transfers",
                json={
                    "from_account_id": source,
                    "to_account_id": destination,
                    "amount_paise": 80,
                },
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(transfer_to, [first_destination, second_destination])
        )

    with TestClient(app) as client:
        balances = [
            client.get(f"/accounts/{account_id}/balance").json()["balance_paise"]
            for account_id in [source, first_destination, second_destination]
        ]

    assert sorted(results) == [200, 409]
    assert balances[0] == 20
    assert sum(balances) == 100
