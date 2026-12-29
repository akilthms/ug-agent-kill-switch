"""Kill ledger adapters: a JSON file for local use, a Delta table for the deployed app."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from ug_agent_kill_switch.clients.databricks_rest import DatabricksRest
from ug_agent_kill_switch.domains.catalog import record_from_dict, record_to_dict
from ug_agent_kill_switch.domains.models import KillRecord
from ug_agent_kill_switch.domains.statements import quote_name
from ug_agent_kill_switch.ports.ports import KillLedger


class JsonFileKillLedger(KillLedger):
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def _read(self) -> dict[str, dict]:
        if not self._path.exists():
            return {}
        return json.loads(self._path.read_text() or "{}")

    def save(self, record: KillRecord) -> None:
        with self._lock:
            data = self._read()
            data[record.id] = record_to_dict(record)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(data, indent=2))

    def get(self, record_id: str) -> KillRecord | None:
        d = self._read().get(record_id)
        return record_from_dict(d) if d else None

    def list(self, limit: int = 50) -> list[KillRecord]:
        records = [record_from_dict(d) for d in self._read().values()]
        return sorted(records, key=lambda r: r.created_at, reverse=True)[:limit]


class DeltaKillLedger(KillLedger):
    """One row per kill in a UC Delta table, written with the SQL Statement Execution API.

    The table is the audit trail: it survives app redeploys and is queryable next to
    ``system.access.audit``, which separately logs each suspend/resume the switch performs.
    """

    TIMEOUT_S = 120

    def __init__(self, rest: DatabricksRest, warehouse_id: str, table: str) -> None:
        self._rest = rest
        self._wh = warehouse_id
        self._table = quote_name(table)
        self._ready = False

    def _sql(self, statement: str, params: list[dict] | None = None) -> list[list]:
        resp = self._rest.post("/api/2.0/sql/statements", {
            "warehouse_id": self._wh,
            "statement": statement,
            "parameters": params or [],
            "wait_timeout": "30s",
            "disposition": "INLINE",
            "format": "JSON_ARRAY",
        })
        deadline = time.monotonic() + self.TIMEOUT_S
        while resp.get("status", {}).get("state") in ("PENDING", "RUNNING"):
            if time.monotonic() > deadline:
                self._rest.post(f"/api/2.0/sql/statements/{resp['statement_id']}/cancel")
                raise RuntimeError(f"Ledger SQL timed out after {self.TIMEOUT_S}s; is the warehouse running?")
            time.sleep(1)
            resp = self._rest.get(f"/api/2.0/sql/statements/{resp['statement_id']}")
        status = resp.get("status", {})
        if status.get("state") != "SUCCEEDED":
            raise RuntimeError(f"Ledger SQL failed: {status.get('error', {}).get('message', status)}")
        return (resp.get("result") or {}).get("data_array") or []

    def _ensure(self) -> None:
        if self._ready:
            return
        self._sql(
            f"CREATE TABLE IF NOT EXISTS {self._table} ("
            "id STRING NOT NULL, agent STRING, operator STRING, status STRING, reason STRING, "
            "created_at TIMESTAMP, updated_at TIMESTAMP, payload STRING) "
            "COMMENT 'Agent kill switch ledger: one row per kill, updated on restore.'"
        )
        self._ready = True

    def save(self, record: KillRecord) -> None:
        self._ensure()
        d = record_to_dict(record)
        self._sql(
            f"MERGE INTO {self._table} t USING (SELECT :id AS id) s ON t.id = s.id "
            "WHEN MATCHED THEN UPDATE SET status = :status, updated_at = current_timestamp(), payload = :payload "
            "WHEN NOT MATCHED THEN INSERT (id, agent, operator, status, reason, created_at, updated_at, payload) "
            "VALUES (:id, :agent, :operator, :status, :reason, CAST(:created_at AS TIMESTAMP), "
            "current_timestamp(), :payload)",
            [
                {"name": "id", "value": record.id},
                {"name": "agent", "value": record.agent or ""},
                {"name": "operator", "value": record.operator},
                {"name": "status", "value": record.status},
                {"name": "reason", "value": record.reason},
                {"name": "created_at", "value": record.created_at.isoformat()},
                {"name": "payload", "value": json.dumps(d)},
            ],
        )

    def get(self, record_id: str) -> KillRecord | None:
        self._ensure()
        rows = self._sql(f"SELECT payload FROM {self._table} WHERE id = :id",
                         [{"name": "id", "value": record_id}])
        return record_from_dict(json.loads(rows[0][0])) if rows else None

    def list(self, limit: int = 50) -> list[KillRecord]:
        self._ensure()
        rows = self._sql(f"SELECT payload FROM {self._table} ORDER BY created_at DESC LIMIT {int(limit)}")
        return [record_from_dict(json.loads(r[0])) for r in rows]
