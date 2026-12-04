import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateAccountRequest(StrictModel):
    owner: str | None = Field(default=None, min_length=1, max_length=120)


class AccountResponse(StrictModel):
    account_id: int
    owner: str | None
    balance_paise: int


class AmountRequest(StrictModel):
    amount_paise: Annotated[int, Field(strict=True, gt=0)]


class TransferRequest(AmountRequest):
    from_account_id: Annotated[int, Field(strict=True, gt=0)]
    to_account_id: Annotated[int, Field(strict=True, gt=0)]


class BalanceResponse(StrictModel):
    account_id: int
    balance_paise: int


class TransferResponse(StrictModel):
    transfer_id: str
    from_account_id: int
    to_account_id: int
    amount_paise: int


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def _initialize_database(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(db_path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner TEXT,
                balance_paise INTEGER NOT NULL DEFAULT 0
                    CHECK (balance_paise >= 0)
            );
            CREATE TABLE IF NOT EXISTS idempotency_keys (
                key TEXT PRIMARY KEY,
                request_hash TEXT NOT NULL,
                response_json TEXT NOT NULL
            );
            """
        )


def create_app(db_path: str | Path | None = None) -> FastAPI:
    database_path = Path(
        db_path or os.environ.get("WALLET_DB_PATH", "wallet.db")
    ).resolve()
    _initialize_database(database_path)

    app = FastAPI(title="Small Wallet API", version="1.0.0")

    @app.post(
        "/accounts",
        response_model=AccountResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_account(request: CreateAccountRequest) -> AccountResponse:
        with closing(_connect(database_path)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "INSERT INTO accounts (owner) VALUES (?)", (request.owner,)
            )
            account_id = cursor.lastrowid
            connection.commit()
        return AccountResponse(
            account_id=account_id, owner=request.owner, balance_paise=0
        )

    @app.post(
        "/accounts/{account_id}/deposit",
        response_model=BalanceResponse,
    )
    def deposit(account_id: int, request: AmountRequest) -> BalanceResponse:
        with closing(_connect(database_path)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE accounts SET balance_paise = balance_paise + ? "
                "WHERE id = ?",
                (request.amount_paise, account_id),
            )
            if cursor.rowcount == 0:
                connection.rollback()
                raise HTTPException(status_code=404, detail="Account not found")
            balance = connection.execute(
                "SELECT balance_paise FROM accounts WHERE id = ?", (account_id,)
            ).fetchone()["balance_paise"]
            connection.commit()
        return BalanceResponse(account_id=account_id, balance_paise=balance)

    @app.get(
        "/accounts/{account_id}/balance",
        response_model=BalanceResponse,
    )
    def get_balance(account_id: int) -> BalanceResponse:
        with closing(_connect(database_path)) as connection:
            row = connection.execute(
                "SELECT balance_paise FROM accounts WHERE id = ?", (account_id,)
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Account not found")
        return BalanceResponse(
            account_id=account_id, balance_paise=row["balance_paise"]
        )

    @app.post("/transfers", response_model=TransferResponse)
    def transfer(
        request: TransferRequest,
        idempotency_key: Annotated[
            str | None, Header(alias="Idempotency-Key", min_length=1, max_length=255)
        ] = None,
    ) -> TransferResponse:
        if request.from_account_id == request.to_account_id:
            raise HTTPException(
                status_code=400, detail="Source and destination must differ"
            )

        request_hash = hashlib.sha256(
            json.dumps(request.model_dump(), sort_keys=True).encode("utf-8")
        ).hexdigest()

        with closing(_connect(database_path)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if idempotency_key is not None:
                previous = connection.execute(
                    "SELECT request_hash, response_json FROM idempotency_keys "
                    "WHERE key = ?",
                    (idempotency_key,),
                ).fetchone()
                if previous is not None:
                    connection.rollback()
                    if previous["request_hash"] != request_hash:
                        raise HTTPException(
                            status_code=409,
                            detail="Idempotency key was already used for another request",
                        )
                    return TransferResponse.model_validate_json(
                        previous["response_json"]
                    )

            accounts = connection.execute(
                "SELECT id FROM accounts WHERE id IN (?, ?)",
                (request.from_account_id, request.to_account_id),
            ).fetchall()
            if len(accounts) != 2:
                connection.rollback()
                raise HTTPException(status_code=404, detail="Account not found")

            debit = connection.execute(
                "UPDATE accounts SET balance_paise = balance_paise - ? "
                "WHERE id = ? AND balance_paise >= ?",
                (
                    request.amount_paise,
                    request.from_account_id,
                    request.amount_paise,
                ),
            )
            if debit.rowcount == 0:
                available_balance = connection.execute(
                    "SELECT balance_paise FROM accounts WHERE id = ?",
                    (request.from_account_id,),
                ).fetchone()["balance_paise"]
                connection.rollback()
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Insufficient funds in account {request.from_account_id}: "
                        f"available {available_balance} paise, "
                        f"requested {request.amount_paise} paise"
                    ),
                )
            connection.execute(
                "UPDATE accounts SET balance_paise = balance_paise + ? "
                "WHERE id = ?",
                (request.amount_paise, request.to_account_id),
            )
            response = TransferResponse(
                transfer_id=str(uuid.uuid4()),
                from_account_id=request.from_account_id,
                to_account_id=request.to_account_id,
                amount_paise=request.amount_paise,
            )
            if idempotency_key is not None:
                connection.execute(
                    "INSERT INTO idempotency_keys "
                    "(key, request_hash, response_json) VALUES (?, ?, ?)",
                    (
                        idempotency_key,
                        request_hash,
                        response.model_dump_json(),
                    ),
                )
            connection.commit()
        return response

    return app


app = create_app()
