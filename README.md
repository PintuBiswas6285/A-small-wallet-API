# Small Wallet API

A small FastAPI service that stores balances as integer paise in SQLite. Transfers run inside a SQLite `BEGIN IMMEDIATE` transaction, so concurrent requests cannot spend the same funds. An optional `Idempotency-Key` header makes repeated transfer requests safe.

## Quick start (Windows PowerShell)

These commands clone the repository into the `Desktop` folder inside your Windows user folder (for example, `C:\Users\YourName\Desktop\A-small-wallet-API`):

```powershell
cd "$HOME\Desktop"
git clone https://github.com/PintuBiswas6285/A-small-wallet-API.git
cd A-small-wallet-API

py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

python -m uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive docs are at `http://127.0.0.1:8000/docs`. The SQLite database is created as `wallet.db` in the project folder. Set `WALLET_DB_PATH` to change its location.

If PowerShell prevents virtual-environment activation, skip the activation line and use the virtual environment's Python directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

To update an existing clone on your Desktop with the latest `main` branch:

```powershell
cd "$HOME\Desktop\A-small-wallet-API"
git pull origin main
```

## API

- `POST /accounts` — create an account; optional JSON body: `{"owner":"Alice"}`
- `POST /accounts/{account_id}/deposit` — add `{"amount_paise":1000}`
- `POST /transfers` — transfer `{"from_account_id":1,"to_account_id":2,"amount_paise":250}`
- `GET /accounts/{account_id}/balance` — read the balance in paise

Amounts must be positive whole numbers of paise. Transfers that would overdraw an account return `409 Conflict` with the source account's available and requested balance. Include `Idempotency-Key: <unique-key>` on a transfer to safely retry it; reusing a key with different transfer data returns `409 Conflict`.

## Tests

Run from the project folder with the virtual environment activated:

```powershell
python -m pytest
```

Tests cover a successful transfer, a refused overdraft, idempotent retries, and concurrent transfers preserving the total balance.

## One thing I'd change

For a production wallet, I would add an immutable ledger and derive balances from ledger entries, rather than keeping only the current account balance.
