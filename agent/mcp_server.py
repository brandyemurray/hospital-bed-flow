"""MCP server exposing the five placement tools (ADR 0006). There is deliberately no approve/assign tool.

    python -m agent.mcp_server            # stdio transport, for any MCP-capable agent
"""
from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

from bedflow.store_sqlite import SqliteStore

from .tools import PlacementTools

mcp = MCPServer("bed-flow-placement")
_tools = PlacementTools(SqliteStore(os.getenv("BEDFLOW_DB", "bedflow.db")))


@mcp.tool()
def get_bed_board(hospital_id: str, unit_type: str | None = None, status: str | None = None) -> dict:
    """Current beds in one hospital (max 200), with versions, room features, unit occupancy and board freshness."""
    return _tools.get_bed_board(hospital_id, unit_type, status)


@mcp.tool()
def get_patient_needs(encounter_id: str) -> dict:
    """Placement attributes for one encounter awaiting a bed. Pseudonymized; no identifiers or notes."""
    return _tools.get_patient_needs(encounter_id)


@mcp.tool()
def check_eligibility(encounter_id: str, bed_ids: list[str]) -> dict:
    """Run deterministic rules R01-R08 for one encounter against up to 50 beds."""
    return _tools.check_eligibility(encounter_id, bed_ids)


@mcp.tool()
def predict_length_of_stay(encounter_id: str) -> dict:
    """Latest length-of-stay prediction (advisory). Includes prediction_id to cite."""
    return _tools.predict_length_of_stay(encounter_id)


@mcp.tool()
def propose_placement(encounter_id: str, candidates: list[dict]) -> dict:
    """Store up to 3 ranked, cited bed recommendations as PENDING_APPROVAL. Re-validated server-side.
    A human must approve in the bed board UI; this tool cannot assign a bed."""
    return _tools.propose_placement(encounter_id, candidates, source="mcp")


if __name__ == "__main__":
    mcp.run()
