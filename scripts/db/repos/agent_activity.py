"""Space-scoped, read-only projection of live background Agent runs."""
from __future__ import annotations

from ..core import _fetchall, _fetchone, get_db


_LIVE = "r.space_id = ? AND r.status IN ('pending', 'running')"
_PENDING_APPROVAL = """
    EXISTS (SELECT 1 FROM agent_tool_approvals a INDEXED BY idx_agent_approvals_run
            WHERE a.run_id = r.id AND a.space_id = r.space_id AND a.status = 'pending')
"""


async def get_agent_activity(space_id: str, limit: int = 50, offset: int = 0) -> dict:
    async with get_db() as conn:
        # Counts, page ordering, and child rows must describe the same snapshot.
        await conn.execute("BEGIN")
        counts = await _fetchone(conn, f"""
            SELECT COUNT(*) AS active, COALESCE(SUM({_PENDING_APPROVAL}), 0) AS waiting
            FROM agent_runs r INDEXED BY idx_agent_runs_status WHERE {_LIVE}
        """, (space_id,))
        overview = {"activeCount": counts["active"], "waitingCount": counts["waiting"],
                    "hasMore": offset + limit < counts["active"], "runs": []}
        if limit == 0 or offset >= counts["active"]:
            return overview

        rows = await _fetchall(conn, f"""
            WITH page AS (
                SELECT r.id, r.space_id, r.requirement, r.team_name, r.team_id, r.run_kind,
                       r.project_id, r.status, r.phase, e.id AS event_id,
                       MAX(CASE WHEN a.status = 'pending' THEN 1 ELSE 0 END) AS waiting,
                       MAX(r.created_at, COALESCE(r.started_at, 0), COALESCE(e.created_at, 0),
                           COALESCE(MAX(COALESCE(a.decided_at, a.created_at)), 0)) AS updated_at
                FROM agent_runs r INDEXED BY idx_agent_runs_status
                LEFT JOIN agent_tool_approvals a INDEXED BY idx_agent_approvals_run
                    ON a.run_id = r.id AND a.space_id = r.space_id
                LEFT JOIN agent_run_events e ON e.id = (
                    SELECT id FROM agent_run_events INDEXED BY idx_agent_run_events_run
                    WHERE run_id = r.id AND space_id = r.space_id ORDER BY id DESC LIMIT 1
                )
                WHERE {_LIVE}
                GROUP BY r.id
                ORDER BY waiting DESC, updated_at DESC, r.id
                LIMIT ? OFFSET ?
            )
            SELECT p.*, project.name AS project_name, t.title AS task_title, e.type, e.created_at AS event_at,
                   CASE WHEN json_valid(e.data) THEN
                       substr(COALESCE(json_extract(e.data, '$.message'),
                                       json_extract(e.data, '$.step')), 1, 240)
                   END AS event_message
            FROM page p LEFT JOIN agent_run_events e ON e.id = p.event_id
            LEFT JOIN software_projects project ON project.id = p.project_id AND project.space_id = p.space_id
            LEFT JOIN tasks t ON t.space_id = p.space_id AND t.id = (
                SELECT c.task_id FROM chat_task_routes c
                WHERE c.space_id = p.space_id AND c.task_id IS NOT NULL AND json_valid(c.receipt)
                  AND json_type(c.receipt, '$.runId') = 'text'
                  AND CAST(json_extract(c.receipt, '$.runId') AS TEXT) = p.id
                ORDER BY c.rowid DESC LIMIT 1
            )
            ORDER BY p.waiting DESC, p.updated_at DESC, p.id
        """, (space_id, limit, offset))
        runs = {r["id"]: {
            "id": r["id"], "requirement": r["requirement"], "teamName": r["team_name"],
            "status": r["status"], "phase": r["phase"], "projectId": r["project_id"],
            "projectName": r["project_name"], "taskTitle": r["task_title"],
            "runKind": r["run_kind"], "updatedAt": r["updated_at"],
            "activeNodes": [], "pendingApprovals": [],
            "lastEvent": {"type": r["type"], "message": r["event_message"],
                          "createdAt": r["event_at"]} if r["event_id"] is not None else None,
        } for r in rows}
        ids = ", ".join("?" for _ in runs)
        params = (space_id, *runs)
        nodes = await _fetchall(conn, f"""
            SELECT run_id, node_id AS id, node_name AS name FROM agent_run_nodes INDEXED BY idx_agent_run_nodes_run
            WHERE space_id = ? AND run_id IN ({ids}) AND status = 'running'
            ORDER BY started_at, node_id
        """, params)
        for node in nodes:
            runs[node["run_id"]]["activeNodes"].append({"id": node["id"], "name": node["name"]})

        development = [r["id"] for r in rows if r["run_kind"] == "development" and r["status"] == "running"]
        if development:
            placeholders = ", ".join("?" for _ in development)
            stages = await _fetchall(conn, f"""
                SELECT DISTINCT s.run_id, s.stage_node_id AS id,
                       COALESCE((
                           SELECT json_extract(n.value, '$.name')
                           FROM json_each(CASE WHEN json_valid(r.team_snapshot)
                                               THEN r.team_snapshot END, '$.nodes') n
                           WHERE json_extract(n.value, '$.id') = s.stage_node_id LIMIT 1
                       ), s.stage_node_id) AS name
                FROM development_run_steps s INDEXED BY idx_development_steps_run
                JOIN agent_runs r ON r.id = s.run_id AND r.space_id = s.space_id
                WHERE s.space_id = ? AND s.run_id IN ({placeholders}) AND s.status = 'running'
                  AND s.stage_node_id IS NOT NULL AND s.iteration = r.iteration AND s.phase = r.phase
                ORDER BY s.run_id, s.stage_node_id
            """, (space_id, *development))
            for stage in stages:
                runs[stage["run_id"]]["activeNodes"].append({"id": stage["id"], "name": stage["name"]})

        approvals = await _fetchall(conn, f"""
            SELECT run_id, id, tool, node_id, created_at FROM agent_tool_approvals INDEXED BY idx_agent_approvals_run
            WHERE space_id = ? AND run_id IN ({ids}) AND status = 'pending'
            ORDER BY created_at, id
        """, params)
        for a in approvals:
            runs[a["run_id"]]["pendingApprovals"].append({
                "id": a["id"], "tool": a["tool"], "nodeId": a["node_id"], "createdAt": a["created_at"],
            })

        # Pre-team role runs recorded phase boundaries as events, without node rows.
        legacy = [r["id"] for r in rows if r["status"] == "running" and r["team_id"] is None
                  and r["run_kind"] == "dag" and not runs[r["id"]]["activeNodes"]]
        if legacy:
            placeholders = ", ".join("(?)" for _ in legacy)
            phases = await _fetchall(conn, f"""
                WITH selected(run_id) AS (VALUES {placeholders})
                SELECT e.run_id, json_extract(e.data, '$.phase') AS role,
                       json_extract(e.data, '$.label') AS name
                FROM selected JOIN agent_run_events e ON e.id = (
                    SELECT id FROM agent_run_events INDEXED BY idx_agent_run_events_run
                    WHERE run_id = selected.run_id AND space_id = ?
                      AND type IN ('phase_start', 'complete', 'error')
                    ORDER BY id DESC LIMIT 1
                )
                WHERE e.type = 'phase_start' AND json_valid(e.data)
            """, (*legacy, space_id))
            for phase in phases:
                if phase["role"]:
                    runs[phase["run_id"]]["activeNodes"].append({
                        "id": phase["role"], "name": phase["name"] or phase["role"],
                    })

        overview["runs"] = list(runs.values())
        return overview
