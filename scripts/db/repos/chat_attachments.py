"""Metadata only: PDF and extracted passages live outside SQLite."""
from __future__ import annotations

import time
from ..core import get_db, _fetchall, _fetchone


def _attachment(row):
    return {"id": row["id"], "fileName": row["file_name"], "fileSize": row["file_size"],
            "pageCount": row["page_count"], "charCount": row["char_count"], "fileType": "pdf"}


async def save_chat_attachment(item, conversation_id: str, space_id: str) -> bool:
    async with get_db() as conn:
        cursor = await conn.execute("""
            INSERT INTO chat_attachments
                (id, space_id, conversation_id, file_name, file_size, page_count, char_count, created_at)
            SELECT ?, ?, ?, ?, ?, ?, ?, ? WHERE EXISTS
                (SELECT 1 FROM conversations WHERE id = ? AND space_id = ?)
            AND (SELECT COUNT(*) FROM chat_attachments WHERE conversation_id = ? AND space_id = ?) < 20
        """, (item["id"], space_id, conversation_id, item["fileName"], item["fileSize"],
              item["pageCount"], item["charCount"], int(time.time() * 1000),
              conversation_id, space_id, conversation_id, space_id))
        return cursor.rowcount > 0


async def get_chat_attachment(attachment_id: str, conversation_id: str, space_id: str):
    async with get_db() as conn:
        row = await _fetchone(conn, "SELECT * FROM chat_attachments WHERE id = ? AND conversation_id = ? AND space_id = ?",
                              (attachment_id, conversation_id, space_id))
        return _attachment(row) if row else None


async def list_chat_attachments(conversation_id: str, space_id: str):
    async with get_db() as conn:
        rows = await _fetchall(conn, "SELECT * FROM chat_attachments WHERE conversation_id = ? AND space_id = ? ORDER BY created_at",
                               (conversation_id, space_id))
        return [_attachment(row) for row in rows]


async def delete_unused_chat_attachment(attachment_id: str, conversation_id: str, space_id: str) -> bool:
    async with get_db() as conn:
        cursor = await conn.execute("""
            DELETE FROM chat_attachments WHERE id = ? AND conversation_id = ? AND space_id = ?
            AND NOT EXISTS (
                SELECT 1 FROM chat_messages m, json_each(m.metadata, '$.attachments') a
                WHERE m.conversation_id = ? AND m.space_id = ?
                AND CASE WHEN a.type = 'object' THEN json_extract(a.value, '$.id') END = ?
            )
        """, (attachment_id, conversation_id, space_id, conversation_id, space_id, attachment_id))
        return cursor.rowcount > 0


__all__ = ["save_chat_attachment", "get_chat_attachment", "list_chat_attachments", "delete_unused_chat_attachment"]
