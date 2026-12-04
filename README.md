# Small Wallet API

A small FastAPI service that stores balances as integer paise in SQLite. Transfers run inside a SQLite `BEGIN IMMEDIATE` transaction, so concurrent requests cannot spend the same funds. An optional `Idempotency-Key` header makes repeated transfer requests safe.

## Run

From this directory, install dependencies and start the API:

```bash
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive docs are at `/docs`. The database is `wallet.db` in the current directory. Set `WALLET_DB_PATH` to change its location.

## API

- `POST /accounts` — create an account; optional JSON body: `{"owner":"Alice"}`
- `POST /accounts/{account_id}/deposit` — add `{"amount_paise":1000}`
- `POST /transfers` — transfer `{"from_account_id":1,"to_account_id":2,"amount_paise":250}`
- `GET /accounts/{account_id}/balance` — read the balance in paise

Amounts must be positive whole numbers of paise. Transfers that would overdraw an account return `409 Conflict` with the source account's available and requested balance. Include `Idempotency-Key: <unique-key>` on a transfer to safely retry it; reusing a key with different transfer data returns `409 Conflict`.

## Tests

```bash
python -m pytest
```

Tests cover a successful transfer, a refused overdraft, idempotent retries, and concurrent transfers preserving the total balance.

## One thing I'd change

For a production wallet, I would add an immutable ledger and derive balances from ledger entries, rather than keeping only the current account balance.
