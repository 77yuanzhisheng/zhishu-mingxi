"""Business logic for mastery updates and learning reports."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from backend.learning.database import connection_scope, init_database
from backend.learning.models import (
    AbilityModule,
    AbilityProfile,
    AbilityRadarItem,
    AbilityTrendItem,
    AbilityWeakNode,
    AnswerEvent,
    AnswerEventsResponse,
    AnswerQuestionSnapshot,
    AnswerQuestionType,
    CompanionDurationAdvice,
    CompanionSource,
    CompanionTodayPlan,
    CompanionWrongItem,
    CompanionWrongReview,
    LearningReport,
    LearningCompanionResponse,
    MasteryDetail,
    MasteryUpdateResponse,
    NodeLearningEvidence,
    NodeLearningInsight,
    RadarModule,
)

if TYPE_CHECKING:
    from backend.chat.llm import LLMClient


MAX_AI_SUMMARY_CHARS = 50


MODULE_PREFIXES = {
    "pl": "命题逻辑",
    "fl": "谓词逻辑",
    "st": "集合论",
    "mi": "数学归纳法",
    "rel": "关系",
    "gt": "图论",
}

MODULES = tuple(MODULE_PREFIXES.values())

# Leaf-item counts from the repository's current /kb/knowledge-graph contract.
# Keeping the snapshot here avoids coupling learning analytics to KB initialization.
MODULE_NODE_TOTALS = {
    "命题逻辑": 15,
    "谓词逻辑": 10,
    "集合论": 12,
    "数学归纳法": 8,
    "关系": 17,
    "图论": 17,
}

PRACTICE_TARGET = 10
MIN_GRADED_FOR_NODE_STATUS = 3
AGENT_CONTEXT_ITEMS_PER_SECTION = 4
AGENT_CONTEXT_MAX_CHARS = 1200
COMPANION_EXERCISE_TARGET = 3
COMPANION_TARGET_ACCURACY = 0.8
COMPANION_RECENT_EVENT_LIMIT = 100
COMPANION_MIN_MINUTES = 15
COMPANION_MAX_MINUTES = 60
COMPANION_MIN_PRACTICE_MINUTES = 10
COMPANION_MAX_PRACTICE_MINUTES = 25
COMPANION_MINUTES_PER_EXERCISE = 5
COMPANION_MINUTES_PER_WRONG_ANSWER = 5
COMPANION_MAX_REVIEW_MINUTES = 30
COMPANION_SUMMARY_MINUTES = 5


class UserNotFoundError(LookupError):
    """Raised when a learning operation references an unknown user."""


def calculate_level(correct_count: int, total_count: int) -> int:
    """Calculate the 0-4 mastery level from cumulative accuracy."""

    if total_count == 0:
        return 0
    accuracy = correct_count / total_count
    if accuracy < 0.30:
        return 1
    if accuracy <= 0.60:
        return 2
    if accuracy <= 0.85:
        return 3
    return 4


def module_for_node(node_id: str) -> str:
    """Map a knowledge-graph node ID to one of the six frontend modules."""

    prefix = node_id.strip().lower().split("_", maxsplit=1)[0]
    return MODULE_PREFIXES.get(prefix, "其他")


def _normalized_module(node_id: str, supplied_module: str) -> str:
    """Use the centralized node-prefix mapping whenever the prefix is known."""

    mapped = module_for_node(node_id)
    return mapped if mapped != "其他" else supplied_module.strip()


def _row_to_event(row: sqlite3.Row) -> AnswerEvent:
    return AnswerEvent(
        event_id=row["id"],
        user_id=row["user_id"],
        question_id=row["question_id"],
        question_type=row["question_type"],
        module=row["module"],
        node_id=row["node_id"],
        is_correct=bool(row["is_correct"]) if row["is_correct"] is not None else None,
        duration_ms=row["duration_ms"],
        answer_text=row["answer_text"],
        created_at=row["created_at"],
    )


def insert_answer_event(
    connection: sqlite3.Connection,
    *,
    user_id: int,
    question_id: str | int,
    question_type: AnswerQuestionType,
    module: str,
    node_id: str,
    is_correct: bool | None,
    duration_ms: int | None,
    answer_text: str,
    created_at: datetime | str | None = None,
    validate_user: bool = True,
) -> AnswerEvent:
    """Insert one event using an existing transaction, without changing mastery."""

    if validate_user and connection.execute(
        "SELECT 1 FROM users WHERE id = ?", (user_id,)
    ).fetchone() is None:
        raise UserNotFoundError(f"用户 {user_id} 不存在")
    if question_type not in {"single", "fill", "calc", "proof", "exam"}:
        raise ValueError("不支持的 question_type")
    if duration_ms is not None and duration_ms < 0:
        raise ValueError("duration_ms 不能小于 0")

    clean_node_id = node_id.strip()
    timestamp = created_at or datetime.now(timezone.utc)
    created_at_text = timestamp.isoformat() if isinstance(timestamp, datetime) else timestamp
    cursor = connection.execute(
        """
        INSERT INTO answer_events (
            user_id, question_id, question_type, module, node_id,
            is_correct, duration_ms, answer_text, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            str(question_id).strip(),
            question_type,
            _normalized_module(clean_node_id, module),
            clean_node_id,
            int(is_correct) if is_correct is not None else None,
            duration_ms,
            answer_text,
            created_at_text,
        ),
    )
    row = connection.execute(
        "SELECT * FROM answer_events WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    return _row_to_event(row)


def record_learning_result(
    connection: sqlite3.Connection,
    *,
    user_id: int,
    question_id: str | int,
    question_type: AnswerQuestionType,
    module: str,
    node_id: str,
    is_correct: bool | None,
    duration_ms: int | None,
    answer_text: str,
    created_at: datetime | str | None = None,
    validate_user: bool = True,
    apply_mastery: bool = True,
) -> tuple[AnswerEvent, MasteryDetail | None]:
    """Atomically record a result and update mastery when it is graded.

    Self-practice, exams and future grading integrations should share this
    entry point. ``is_correct=None`` is persisted but never changes mastery.
    """

    event = insert_answer_event(
        connection,
        user_id=user_id,
        question_id=question_id,
        question_type=question_type,
        module=module,
        node_id=node_id,
        is_correct=is_correct,
        duration_ms=duration_ms,
        answer_text=answer_text,
        created_at=created_at,
        validate_user=validate_user,
    )
    mastery = None
    if apply_mastery and is_correct is not None:
        mastery = _update_mastery_in_transaction(
            connection,
            user_id=user_id,
            node_id=node_id,
            correct=is_correct,
            occurred_at=event.created_at,
        )
    return event, mastery


def create_answer_event(
    *,
    user_id: int,
    question_id: str,
    question_type: AnswerQuestionType,
    module: str,
    node_id: str,
    is_correct: bool | None,
    duration_ms: int | None,
    answer_text: str,
    database_path: str | Path | None = None,
    created_at: datetime | str | None = None,
    question_snapshot: AnswerQuestionSnapshot | None = None,
) -> AnswerEvent:
    """Record self-practice and update mastery when the result is known."""

    init_database(database_path)
    with connection_scope(database_path) as connection:
        event, _ = record_learning_result(
            connection,
            user_id=user_id,
            question_id=question_id,
            question_type=question_type,
            module=module,
            node_id=node_id,
            is_correct=is_correct,
            duration_ms=duration_ms,
            answer_text=answer_text,
            created_at=created_at,
        )
        if question_snapshot is not None:
            connection.execute(
                """
                INSERT INTO answer_question_snapshots
                    (event_id, content, options_json, correct_answer)
                VALUES (?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    question_snapshot.content,
                    json.dumps(question_snapshot.options, ensure_ascii=False),
                    question_snapshot.correct_answer,
                ),
            )
        return event


def get_answer_events(
    user_id: int,
    *,
    limit: int = 50,
    offset: int = 0,
    question_type: AnswerQuestionType | None = None,
    node_id: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    wrong_only: bool = False,
    exam_class_id: int | None = None,
    database_path: str | Path | None = None,
) -> AnswerEventsResponse:
    """Return a filtered, reverse-chronological answer-event timeline."""

    if not 1 <= limit <= 200:
        raise ValueError("limit 必须在 1 到 200 之间")
    if offset < 0:
        raise ValueError("offset 不能小于 0")
    if start_time and end_time and start_time > end_time:
        raise ValueError("start_time 不能晚于 end_time")
    init_database(database_path)
    filters = ["user_id = ?"]
    parameters: list[object] = [user_id]
    if wrong_only:
        filters.append("is_correct = 0")
    if exam_class_id is not None:
        filters.append("""
            (question_type <> 'exam' OR EXISTS (
                SELECT 1
                FROM exam_questions q
                JOIN exams e ON e.id = q.exam_id
                JOIN exam_answers a ON a.question_id = q.id
                JOIN exam_submissions s ON s.id = a.submission_id
                WHERE q.id = CAST(answer_events.question_id AS INTEGER)
                  AND CAST(q.id AS TEXT) = answer_events.question_id
                  AND e.class_id = ?
                  AND s.user_id = answer_events.user_id
            ))
        """)
        parameters.append(exam_class_id)
    if question_type:
        filters.append("question_type = ?")
        parameters.append(question_type)
    if node_id:
        filters.append("node_id = ?")
        parameters.append(node_id.strip())
    if start_time:
        filters.append("created_at >= ?")
        parameters.append(start_time.isoformat())
    if end_time:
        filters.append("created_at <= ?")
        parameters.append(end_time.isoformat())
    where_clause = " AND ".join(filters)

    with connection_scope(database_path) as connection:
        if connection.execute(
            "SELECT 1 FROM users WHERE id = ?", (user_id,)
        ).fetchone() is None:
            raise UserNotFoundError(f"用户 {user_id} 不存在")
        total = connection.execute(
            f"SELECT COUNT(*) AS count FROM answer_events WHERE {where_clause}",
            parameters,
        ).fetchone()["count"]
        rows = connection.execute(
            f"""
            SELECT * FROM answer_events
            WHERE {where_clause}
            ORDER BY created_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            [*parameters, limit, offset],
        ).fetchall()
    return AnswerEventsResponse(
        events=[_row_to_event(row) for row in rows], total=total, user_id=user_id
    )


def calculate_ability_level(score: float) -> str:
    if score >= 85:
        return "优秀"
    if score >= 70:
        return "良好"
    if score >= 50:
        return "及格"
    return "薄弱"


def _later_timestamp(*timestamps: str | None) -> str | None:
    present = [timestamp for timestamp in timestamps if timestamp]
    return max(present) if present else None


# 班级学情要给整班学生各算一份报告，而原来那是「一个学生跑一轮单查」：32 人的班就是
# 6N 条 SQL、N+4 条连接，线上实测 >20 秒（前端 20 秒的闸门就是这么被撞出来的）。
# 这里把三条按 user_id 过滤的查询放宽成 IN (…)，一次取回整批，组装逻辑一行不改
# —— 于是班级页的库操作数与学生人数无关。

_SCOPE_COLUMNS = frozenset({"user_id", "s.user_id"})


def _user_id_scope(
    user_ids: Sequence[int],
    column: str = "user_id",
) -> tuple[str, list[int]]:
    """拼出 ``user_id IN (?, ?, …)`` 和对应参数。

    ``column`` 会直接进 SQL，所以拿白名单挡一道（两个调用点都是字面量，这行只是保险）。
    **空名单是调用方必须自己挡住的**：``IN ()`` 是语法错误，不是空结果 —— 真拼出来就是
    500，而它现在返回的是一份空报告。
    """

    if column not in _SCOPE_COLUMNS:
        raise ValueError(f"不允许的过滤列：{column}")
    ids = [int(user_id) for user_id in user_ids]
    return f"{column} IN ({', '.join('?' for _ in ids)})", ids


def _group_rows_by_user(rows: Iterable[sqlite3.Row]) -> dict[int, list[sqlite3.Row]]:
    """把批量查询的行按 user_id 分回各人。

    每条查询都补了 ``user_id`` 前缀排序键，所以每个人拿到的行序和单查时一致
    —— 下面的字典和 ``sorted(set(...))`` 都不依赖顺序，保持一致只是为了不必再想这件事。
    """

    grouped: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault(int(row["user_id"]), []).append(row)
    return grouped


def _fetch_node_evidence(
    connection: sqlite3.Connection,
    user_ids: Sequence[int],
) -> tuple[
    dict[int, list[sqlite3.Row]],
    dict[int, list[sqlite3.Row]],
    dict[int, list[sqlite3.Row]],
]:
    """一次取回整批学生的知识点证据，返回 (掌握度行, 答题聚合行, 用户消息行)。

    三条 SQL 都是原来单学生版本的逐字复制（含各自的聚合与过滤），只做两处改动：
    ``user_id = ?`` → ``IN (…)``，以及补一个 ``user_id`` 排序键 + ``GROUP BY`` 分组键。
    """

    ids = [int(user_id) for user_id in user_ids]
    if not ids:
        return {}, {}, {}

    scope, params = _user_id_scope(ids)
    mastery_rows = connection.execute(
        f"""
        SELECT * FROM node_mastery
        WHERE {scope}
        ORDER BY user_id, level ASC, node_id ASC
        """,
        params,
    ).fetchall()
    event_rows = connection.execute(
        f"""
        SELECT user_id,
               node_id,
               COUNT(*) AS question_count,
               SUM(CASE WHEN is_correct IS NOT NULL THEN 1 ELSE 0 END) AS graded_count,
               SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) AS correct_count,
               SUM(CASE WHEN is_correct IS NULL THEN 1 ELSE 0 END) AS pending_count,
               MAX(created_at) AS last_practice_at
        FROM answer_events
        WHERE {scope}
        GROUP BY user_id, node_id
        """,
        params,
    ).fetchall()
    message_scope, message_params = _user_id_scope(ids, column="s.user_id")
    message_rows = connection.execute(
        f"""
        SELECT s.user_id AS user_id, m.id, m.session_id, m.node_ids, m.timestamp
        FROM messages m
        JOIN sessions s ON s.id = m.session_id
        WHERE {message_scope} AND m.role = 'user'
        ORDER BY s.user_id, m.session_id, m.id
        """,
        message_params,
    ).fetchall()

    return (
        _group_rows_by_user(mastery_rows),
        _group_rows_by_user(event_rows),
        _group_rows_by_user(message_rows),
    )


def _node_insights_from_rows(
    mastery_rows: list[sqlite3.Row],
    event_rows: list[sqlite3.Row],
    message_rows: list[sqlite3.Row],
) -> list[NodeLearningInsight]:
    """把已经取好的行合成知识点结论（原来 _build_node_insights 的正文，逐字未改）。"""

    mastery_by_node = {row["node_id"]: row for row in mastery_rows}
    events_by_node = {row["node_id"]: row for row in event_rows}
    chat_by_node: dict[str, dict[str, int | str | None]] = {}
    previous_nodes_by_session: dict[int, set[str]] = {}
    for row in message_rows:
        try:
            parsed_node_ids = json.loads(row["node_ids"])
        except (TypeError, ValueError):
            parsed_node_ids = []
        node_ids = {
            str(node_id).strip()
            for node_id in parsed_node_ids
            if str(node_id).strip()
        }
        previous_nodes = previous_nodes_by_session.get(row["session_id"], set())
        for node_id in node_ids:
            activity = chat_by_node.setdefault(
                node_id,
                {"count": 0, "repeated_count": 0, "last_chat_at": None},
            )
            activity["count"] = int(activity["count"]) + 1
            if node_id in previous_nodes:
                activity["repeated_count"] = int(activity["repeated_count"]) + 1
            activity["last_chat_at"] = _later_timestamp(
                activity["last_chat_at"], row["timestamp"]
            )
        previous_nodes_by_session[row["session_id"]] = node_ids

    node_ids = sorted(set(mastery_by_node) | set(events_by_node) | set(chat_by_node))
    insights: list[NodeLearningInsight] = []
    for node_id in node_ids:
        mastery = mastery_by_node.get(node_id)
        events = events_by_node.get(node_id)
        chat = chat_by_node.get(node_id, {})

        event_question_count = int(events["question_count"]) if events else 0
        event_graded_count = int(events["graded_count"]) if events else 0
        event_correct_count = int(events["correct_count"]) if events else 0
        mastery_total = int(mastery["total_count"]) if mastery else 0
        mastery_correct = int(mastery["correct_count"]) if mastery else 0

        # node_mastery is authoritative for current data; event aggregation is a
        # fallback for historical graded events recorded before unified updates.
        graded_count = mastery_total if mastery_total else event_graded_count
        correct_count = mastery_correct if mastery_total else event_correct_count
        question_count = max(event_question_count, graded_count)
        pending_count = int(events["pending_count"]) if events else 0
        mastery_level = (
            int(mastery["level"])
            if mastery
            else calculate_level(correct_count, graded_count)
        )
        chat_count = int(chat.get("count", 0))
        repeated_chat_count = int(chat.get("repeated_count", 0))

        if graded_count >= MIN_GRADED_FOR_NODE_STATUS:
            status = "掌握" if mastery_level >= 3 else "薄弱"
        elif chat_count > 0 or question_count > 0:
            status = "理解中"
        else:
            status = "未评估"

        last_practice_at = _later_timestamp(
            mastery["last_practice_time"] if mastery else None,
            events["last_practice_at"] if events else None,
        )
        last_chat_at = chat.get("last_chat_at")
        insights.append(
            NodeLearningInsight(
                node_id=node_id,
                module=module_for_node(node_id),
                status=status,
                mastery_level=mastery_level,
                question_count=question_count,
                graded_question_count=graded_count,
                correct_count=correct_count,
                pending_review_count=pending_count,
                accuracy=(
                    round(correct_count / graded_count, 4)
                    if graded_count
                    else None
                ),
                chat_count=chat_count,
                repeated_chat_count=repeated_chat_count,
                last_chat_at=last_chat_at,
                last_practice_at=last_practice_at,
                last_interaction_at=_later_timestamp(last_chat_at, last_practice_at),
                evidence=NodeLearningEvidence(
                    answered_questions=question_count,
                    graded_answers=graded_count,
                    correct_answers=correct_count,
                    pending_review=pending_count,
                    chat_interactions=chat_count,
                    repeated_chat_interactions=repeated_chat_count,
                ),
            )
        )
    return insights


def _build_node_insights(
    connection: sqlite3.Connection,
    user_id: int,
) -> list[NodeLearningInsight]:
    """Combine reliable chat-node links with objective answer evidence.

    Only user messages carrying explicit ``node_ids`` participate. Chat activity
    never increments answer counts or mastery levels.

    单学生入口，签名与行为都不变。批量场景（班级页）走 :func:`build_learning_reports`，
    不要在这里循环 —— 那正是这次要治的 N 次查询。
    """

    mastery_by_user, events_by_user, messages_by_user = _fetch_node_evidence(
        connection, [user_id]
    )
    return _node_insights_from_rows(
        mastery_by_user.get(user_id, []),
        events_by_user.get(user_id, []),
        messages_by_user.get(user_id, []),
    )


def _recent_chat_nodes(insights: list[NodeLearningInsight]) -> list[str]:
    return [
        item.node_id
        for item in sorted(
            (item for item in insights if item.last_chat_at is not None),
            key=lambda item: item.last_chat_at,
            reverse=True,
        )[:10]
    ]


def get_ability_profile(
    user_id: int,
    database_path: str | Path | None = None,
) -> AbilityProfile:
    """Build a live profile from answer performance and reliable chat-node links."""

    init_database(database_path)
    with connection_scope(database_path) as connection:
        if connection.execute(
            "SELECT 1 FROM users WHERE id = ?", (user_id,)
        ).fetchone() is None:
            raise UserNotFoundError(f"用户 {user_id} 不存在")
        mastery_rows = connection.execute(
            "SELECT * FROM node_mastery WHERE user_id = ? ORDER BY node_id", (user_id,)
        ).fetchall()
        event_rows = connection.execute(
            "SELECT module, node_id, is_correct FROM answer_events WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        trend_rows = connection.execute(
            """
            SELECT substr(created_at, 1, 10) AS event_date,
                   COUNT(*) AS practice_count,
                   SUM(CASE WHEN is_correct IS NOT NULL THEN 1 ELSE 0 END) AS graded_count,
                   SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) AS correct_count
            FROM answer_events
            WHERE user_id = ?
            GROUP BY substr(created_at, 1, 10)
            ORDER BY event_date
            """,
            (user_id,),
        ).fetchall()
        node_insights = _build_node_insights(connection, user_id)

    mastery_by_module: dict[str, list[sqlite3.Row]] = {module: [] for module in MODULES}
    for row in mastery_rows:
        module = module_for_node(row["node_id"])
        if module in mastery_by_module:
            mastery_by_module[module].append(row)

    events_by_module: dict[str, list[sqlite3.Row]] = {module: [] for module in MODULES}
    for row in event_rows:
        module = _normalized_module(row["node_id"], row["module"])
        if module in events_by_module:
            events_by_module[module].append(row)

    insights_by_module: dict[str, list[NodeLearningInsight]] = {
        module: [] for module in MODULES
    }
    for insight in node_insights:
        if insight.module in insights_by_module:
            insights_by_module[insight.module].append(insight)

    modules: list[AbilityModule] = []
    for module in MODULES:
        module_mastery = mastery_by_module[module]
        module_insights = insights_by_module[module]
        mastered_nodes = sum(item.status == "掌握" for item in module_insights)
        mastery_ratio = min(1.0, mastered_nodes / MODULE_NODE_TOTALS[module])

        module_events = events_by_module[module]
        graded_events = [row for row in module_events if row["is_correct"] is not None]
        if graded_events:
            accuracy = sum(row["is_correct"] == 1 for row in graded_events) / len(graded_events)
        else:
            total_count = sum(row["total_count"] for row in module_mastery)
            correct_count = sum(row["correct_count"] for row in module_mastery)
            accuracy = correct_count / total_count if total_count else 0.0

        if module_events:
            practice_count = len(module_events)
        else:
            practice_count = sum(row["total_count"] for row in module_mastery)
        practice_score = min(1.0, practice_count / PRACTICE_TARGET)
        score = 100 * (0.5 * mastery_ratio + 0.3 * accuracy + 0.2 * practice_score)
        is_assessed = bool(graded_events) or any(
            row["total_count"] > 0 for row in module_mastery
        )
        modules.append(
            AbilityModule(
                module=module,
                score=round(score, 2),
                level=calculate_ability_level(score) if is_assessed else "未评估",
                mastery_ratio=round(mastery_ratio, 4),
                accuracy=round(accuracy, 4),
                practice_score=round(practice_score, 4),
                question_count=len(module_events),
                chat_count=sum(item.chat_count for item in module_insights),
            )
        )

    weak_nodes = []
    for insight in node_insights:
        if insight.status == "薄弱":
            accuracy = insight.accuracy or 0.0
            reason = (
                "掌握等级较低且正确率不足"
                if accuracy < 0.6
                else "掌握等级较低"
            )
            weak_nodes.append(
                AbilityWeakNode(
                    node_id=insight.node_id,
                    module=insight.module,
                    level=insight.mastery_level,
                    accuracy=round(accuracy, 4),
                    reason=reason,
                )
            )

    trend = []
    for row in trend_rows:
        graded_count = row["graded_count"]
        trend.append(
            AbilityTrendItem(
                date=row["event_date"],
                practice_count=row["practice_count"],
                graded_count=graded_count,
                correct_count=row["correct_count"],
                accuracy=(
                    round(row["correct_count"] / graded_count, 4)
                    if graded_count
                    else None
                ),
            )
        )

    overall_score = round(sum(item.score for item in modules) / len(modules), 2)
    has_assessed_module = any(item.level != "未评估" for item in modules)
    return AbilityProfile(
        user_id=user_id,
        overall_score=overall_score,
        level=calculate_ability_level(overall_score) if has_assessed_module else "未评估",
        modules=modules,
        radar_data=[
            AbilityRadarItem(module=item.module, value=item.score) for item in modules
        ],
        weak_nodes=weak_nodes,
        trend=trend,
        calculation_note=(
            "六模块等权平均；模块分=掌握节点占比×50%+正确率×30%+"
            f"练习量×20%，练习量=min(1, 次数/{PRACTICE_TARGET})；"
            "问答只作为接触度和理解中证据，不增加正确率或掌握等级；"
            f"节点至少有{MIN_GRADED_FOR_NODE_STATUS}次已判定做题后才判定薄弱或掌握"
        ),
        node_insights=node_insights,
        understanding_nodes=[
            item.node_id for item in node_insights if item.status == "理解中"
        ],
        mastered_nodes=[
            item.node_id for item in node_insights if item.status == "掌握"
        ],
        recent_chat_nodes=_recent_chat_nodes(node_insights),
        chat_interaction_count=sum(item.chat_count for item in node_insights),
    )


def _row_to_mastery(row: sqlite3.Row) -> MasteryDetail:
    total_count = int(row["total_count"])
    correct_count = int(row["correct_count"])
    return MasteryDetail(
        user_id=row["user_id"],
        node_id=row["node_id"],
        level=row["level"],
        correct_count=correct_count,
        total_count=total_count,
        last_practice_time=row["last_practice_time"],
        accuracy=round(correct_count / total_count, 4) if total_count else 0.0,
        module=module_for_node(row["node_id"]),
    )


def _update_mastery_in_transaction(
    connection: sqlite3.Connection,
    *,
    user_id: int,
    node_id: str,
    correct: bool,
    occurred_at: datetime | str | None = None,
) -> MasteryDetail:
    """Apply the established mastery algorithm inside the caller's transaction."""

    clean_node_id = node_id.strip()
    timestamp = occurred_at or datetime.now(timezone.utc)
    timestamp_text = timestamp.isoformat() if isinstance(timestamp, datetime) else timestamp
    connection.execute(
        """
        INSERT INTO node_mastery (
            user_id, node_id, level, correct_count, total_count, last_practice_time
        ) VALUES (?, ?, 0, ?, 1, ?)
        ON CONFLICT(user_id, node_id) DO UPDATE SET
            correct_count = correct_count + excluded.correct_count,
            total_count = total_count + 1,
            last_practice_time = excluded.last_practice_time
        """,
        (user_id, clean_node_id, int(correct), timestamp_text),
    )
    counts = connection.execute(
        """
        SELECT correct_count, total_count
        FROM node_mastery
        WHERE user_id = ? AND node_id = ?
        """,
        (user_id, clean_node_id),
    ).fetchone()
    level = calculate_level(counts["correct_count"], counts["total_count"])
    connection.execute(
        "UPDATE node_mastery SET level = ? WHERE user_id = ? AND node_id = ?",
        (level, user_id, clean_node_id),
    )
    row = connection.execute(
        "SELECT * FROM node_mastery WHERE user_id = ? AND node_id = ?",
        (user_id, clean_node_id),
    ).fetchone()
    return _row_to_mastery(row)


def create_user(
    name: str,
    role: str = "student",
    class_id: int | None = None,
    database_path: str | Path | None = None,
) -> int:
    """Create a user for use by the later user/class API phase."""

    init_database(database_path)
    with connection_scope(database_path) as connection:
        cursor = connection.execute(
            "INSERT INTO users (name, role, class_id) VALUES (?, ?, ?)",
            (name, role, class_id),
        )
        return int(cursor.lastrowid)


def update_mastery(
    user_id: int,
    node_id: str,
    correct: bool,
    database_path: str | Path | None = None,
) -> MasteryUpdateResponse:
    """Atomically record one answer and recalculate mastery level."""

    init_database(database_path)
    with connection_scope(database_path) as connection:
        user = connection.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise UserNotFoundError(f"用户 {user_id} 不存在")
        mastery = _update_mastery_in_transaction(
            connection, user_id=user_id, node_id=node_id, correct=correct
        )

    return MasteryUpdateResponse(message="掌握度更新成功", mastery=mastery)


def build_learning_reports(
    connection: sqlite3.Connection,
    user_ids: Sequence[int],
    *,
    include_details: bool = True,
) -> dict[int, LearningReport]:
    """在一份**已经开好的**连接上，给一批学生各算一份学情报告。

    这是单学生报告唯一的实现：``get_learning_report`` 是它取一个人的包装，班级页是它取
    整班 —— 两条路径共用同一段组装代码，所以不可能算出两套不同的结果。

    库操作数与人数无关：三条批量查询 + 每人一次纯 Python 组装。
    ``init_database`` 和 ``connection_scope`` 都归调用方管，这里不再自己开连接。

    ``include_details=False`` 只清空**班级页不读**的明细字段（``node_mastery`` /
    ``node_insights`` / ``understanding_nodes`` / ``mastered_nodes`` / ``recent_chat_nodes``）；
    ``summary`` / ``radar_data`` / ``weak_nodes`` **照常算满** —— 班级页最上面那几个数字
    正是从它们来的，所以它是「少带」而不是「少算」。

    ⚠️ 空名单返回 ``{}``：空班是正常状态，而 ``IN ()`` 是语法错误，不挡就是 500。
    """

    ids = [int(user_id) for user_id in user_ids]
    if not ids:
        return {}

    mastery_by_user, events_by_user, messages_by_user = _fetch_node_evidence(
        connection, ids
    )
    reports: dict[int, LearningReport] = {}
    for user_id in ids:
        mastery_rows = mastery_by_user.get(user_id, [])
        reports[user_id] = _assemble_learning_report(
            user_id,
            mastery_rows,
            _node_insights_from_rows(
                mastery_rows,
                events_by_user.get(user_id, []),
                messages_by_user.get(user_id, []),
            ),
            include_details=include_details,
        )
    return reports


def _assemble_learning_report(
    user_id: int,
    rows: list[sqlite3.Row],
    node_insights: list[NodeLearningInsight],
    *,
    include_details: bool = True,
) -> LearningReport:
    """把掌握度行与知识点结论拼成 LearningReport（原来 get_learning_report 的正文）。"""

    mastery_items = [_row_to_mastery(row) for row in rows]
    weak_nodes = [
        item.node_id for item in node_insights if item.status == "薄弱"
    ]

    grouped_levels: dict[str, list[int]] = {name: [] for name in MODULE_PREFIXES.values()}
    for item in mastery_items:
        if item.module in grouped_levels:
            grouped_levels[item.module].append(item.level)

    radar_data = []
    for module_name, levels in grouped_levels.items():
        average_level = sum(levels) / len(levels) if levels else 0.0
        radar_data.append(
            RadarModule(
                module=module_name,
                average_level=round(average_level, 2),
                value=round(average_level / 4 * 100, 2),
                practiced_nodes=len(levels),
            )
        )

    practiced_count = len(mastery_items)
    mastered_count = sum(item.level >= 3 for item in mastery_items)
    total_answers = sum(item.total_count for item in mastery_items)
    total_correct = sum(item.correct_count for item in mastery_items)
    return LearningReport(
        user_id=user_id,
        node_mastery=mastery_items if include_details else [],
        weak_nodes=weak_nodes,
        radar_data=radar_data,
        summary={
            "practiced_nodes": practiced_count,
            "mastered_nodes": mastered_count,
            "weak_nodes": len(weak_nodes),
            "total_answers": total_answers,
            "overall_accuracy": round(total_correct / total_answers, 4) if total_answers else 0.0,
            "chat_interactions": sum(item.chat_count for item in node_insights),
            "chat_nodes": sum(item.chat_count > 0 for item in node_insights),
            "understanding_nodes": sum(
                item.status == "理解中" for item in node_insights
            ),
        },
        node_insights=node_insights if include_details else [],
        understanding_nodes=(
            [item.node_id for item in node_insights if item.status == "理解中"]
            if include_details
            else []
        ),
        mastered_nodes=(
            [item.node_id for item in node_insights if item.status == "掌握"]
            if include_details
            else []
        ),
        recent_chat_nodes=_recent_chat_nodes(node_insights) if include_details else [],
    )


def get_learning_report(
    user_id: int,
    database_path: str | Path | None = None,
) -> LearningReport:
    """Return raw mastery plus fused per-node evidence and status."""

    init_database(database_path)
    with connection_scope(database_path) as connection:
        user = connection.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise UserNotFoundError(f"用户 {user_id} 不存在")
        reports = build_learning_reports(connection, [user_id])
    return reports[user_id]


def _companion_wrong_items(
    user_id: int,
    database_path: str | Path | None,
) -> list[CompanionWrongItem]:
    """Aggregate real wrong answers from the user's latest graded answer events."""

    from backend.learning.node_names import node_name_map

    with connection_scope(database_path) as connection:
        rows = connection.execute(
            """
            WITH recent_events AS (
                SELECT node_id, is_correct, created_at
                FROM answer_events
                WHERE user_id = ? AND is_correct IS NOT NULL
                ORDER BY created_at DESC, id DESC
                LIMIT ?
            )
            SELECT
                node_id,
                SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END) AS wrong_count,
                SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) AS correct_count,
                COUNT(*) AS practice_count,
                MAX(CASE WHEN is_correct = 0 THEN created_at END) AS recent_error_at
            FROM recent_events
            GROUP BY node_id
            HAVING SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END) > 0
            ORDER BY recent_error_at DESC, node_id
            """,
            (user_id, COMPANION_RECENT_EVENT_LIMIT),
        ).fetchall()

    names = node_name_map()
    return [
        CompanionWrongItem(
            node_id=row["node_id"],
            title=names.get(row["node_id"]) or row["node_id"],
            module=module_for_node(row["node_id"]),
            wrong_count=int(row["wrong_count"]),
            recent_error_at=row["recent_error_at"],
            recent_practice_count=int(row["practice_count"]),
            accuracy=round(int(row["correct_count"]) / int(row["practice_count"]), 4),
        )
        for row in rows
    ]


def _companion_path_nodes(path) -> list[tuple[object, object]]:
    return [
        (stage, node)
        for stage in path.stages
        for node in stage.nodes
    ]


def _companion_reason(
    *,
    title: str,
    insight: NodeLearningInsight | None,
    wrong_item: CompanionWrongItem | None,
    path_position: int | None,
    path_total: int,
    insufficient_data: bool,
) -> str:
    if wrong_item is not None:
        return (
            f"该知识点在最近 {wrong_item.recent_practice_count} 次相关练习中出现 "
            f"{wrong_item.wrong_count} 次错误，建议优先巩固。"
        )
    if insight is not None and insight.graded_question_count > 0:
        accuracy = round((insight.accuracy or 0) * 100)
        return f"该知识点近期已完成 {insight.graded_question_count} 次练习，当前正确率为 {accuracy}%。"
    if insufficient_data:
        return "当前学情数据较少，先从离散数学基础知识点开始建立练习记录。"
    if path_position is not None:
        return f"学习路径将“{title}”排在当前 {path_total} 个任务中的第 {path_position} 位。"
    return "根据当前学情状态，建议从这个知识点开始今天的学习。"


def _companion_duration(
    exercise_count: int,
    total_wrong_answers: int,
) -> CompanionDurationAdvice:
    practice_minutes = 0
    if exercise_count > 0:
        practice_minutes = min(
            COMPANION_MAX_PRACTICE_MINUTES,
            max(
                COMPANION_MIN_PRACTICE_MINUTES,
                exercise_count * COMPANION_MINUTES_PER_EXERCISE,
            ),
        )
    review_minutes = min(
        COMPANION_MAX_REVIEW_MINUTES,
        total_wrong_answers * COMPANION_MINUTES_PER_WRONG_ANSWER,
    )
    total_minutes = practice_minutes + review_minutes + COMPANION_SUMMARY_MINUTES
    total_minutes = min(COMPANION_MAX_MINUTES, total_minutes)
    return CompanionDurationAdvice(
        total_minutes=total_minutes,
        review_minutes=review_minutes,
        practice_minutes=practice_minutes,
        summary_minutes=COMPANION_SUMMARY_MINUTES,
        min_minutes=min(COMPANION_MIN_MINUTES, total_minutes),
        max_minutes=COMPANION_MAX_MINUTES,
    )


def get_learning_companion(
    user_id: int,
    database_path: str | Path | None = None,
) -> LearningCompanionResponse:
    """Build factual, deterministic companion tabs without asking an LLM for numbers."""

    from backend.learning.node_names import node_name_map
    from backend.learning.path_engine import get_learning_path
    from backend.practice.router import count_practice_questions_by_node

    report = get_learning_report(user_id, database_path)
    wrong_items = _companion_wrong_items(user_id, database_path)
    wrong_by_node = {item.node_id: item for item in wrong_items}
    insights = {item.node_id: item for item in report.node_insights}

    question_bank_available = True
    try:
        question_counts = count_practice_questions_by_node()
    except Exception:
        question_counts = {}
        question_bank_available = False

    path_available = True
    path = None
    try:
        path = get_learning_path(user_id, database_path)
    except Exception:
        path_available = False

    path_nodes = _companion_path_nodes(path) if path is not None else []
    selected = next(
        ((stage, node) for stage, node in path_nodes if question_counts.get(node.node_id, 0) > 0),
        path_nodes[0] if path_nodes else None,
    )

    if selected is not None:
        selected_stage, selected_node = selected
        node_id = selected_node.node_id
        title = selected_node.title
        path_position = next(
            index for index, (_, node) in enumerate(path_nodes, start=1) if node.node_id == node_id
        )
        path_stage = selected_stage.stage
        path_stage_title = selected_stage.title
    else:
        fallback_node_ids = [
            *report.weak_nodes,
            *report.understanding_nodes,
            *report.recent_chat_nodes,
            "pl_01_01",
        ]
        node_id = next(
            (candidate for candidate in fallback_node_ids if question_counts.get(candidate, 0) > 0),
            fallback_node_ids[0],
        )
        title = node_name_map().get(node_id) or node_id
        path_position = None
        path_stage = None
        path_stage_title = None

    available_question_count = int(question_counts.get(node_id, 0))
    exercise_count = min(COMPANION_EXERCISE_TARGET, available_question_count)
    insight = insights.get(node_id)
    path_total = len(path_nodes)
    reason = _companion_reason(
        title=title,
        insight=insight,
        wrong_item=wrong_by_node.get(node_id),
        path_position=path_position,
        path_total=path_total,
        insufficient_data=bool(path and path.data_quality.get("status") == "insufficient_data"),
    )
    today_plan = CompanionTodayPlan(
        node_id=node_id,
        title=title,
        reason=reason,
        exercise_count=exercise_count,
        available_question_count=available_question_count,
        target_accuracy=COMPANION_TARGET_ACCURACY,
        available=exercise_count > 0,
        accuracy=insight.accuracy if insight is not None else None,
        recent_practice_count=insight.graded_question_count if insight is not None else 0,
        status=insight.status if insight is not None else "未评估",
        path_position=path_position,
        path_total_nodes=path_total,
        path_stage=path_stage,
        path_stage_title=path_stage_title,
    )
    total_wrong_answers = sum(item.wrong_count for item in wrong_items)
    wrong_review = CompanionWrongReview(
        count=len(wrong_items),
        total_wrong_answers=total_wrong_answers,
        items=wrong_items,
        empty_message="最近练习中没有需要立即巩固的错题，可以继续完成今日计划。",
    )
    return LearningCompanionResponse(
        user_id=user_id,
        today_plan=today_plan,
        wrong_review=wrong_review,
        duration_advice=_companion_duration(exercise_count, total_wrong_answers),
        generated_at=datetime.now(timezone.utc),
        source=CompanionSource(
            learning_profile=True,
            answer_events=True,
            learning_path=path_available,
            question_bank=question_bank_available,
        ),
    )


def _fetch_recent_user_questions(
    user_id: int,
    database_path: str | Path | None,
    limit: int = 8,
) -> list[str]:
    """Get the user's most recent chat questions across all sessions."""

    init_database(database_path)
    with connection_scope(database_path) as connection:
        rows = connection.execute(
            """
            SELECT m.content FROM messages m
            JOIN sessions s ON s.id = m.session_id
            WHERE s.user_id = ? AND m.role = 'user'
            ORDER BY m.id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return [str(row["content"]) for row in rows if row["content"]]


def build_ai_summary(
    user_id: int,
    *,
    llm: "LLMClient | None" = None,
    database_path: str | Path | None = None,
) -> str:
    """Use LLM to summarize the user's learning status in <=50 Chinese characters."""

    from backend.chat.llm import OpenAICompatibleLLM

    if user_id <= 0:
        raise UserNotFoundError(f"用户 {user_id} 不存在")

    report = get_learning_report(user_id, database_path=database_path)
    summary = report.summary or {}
    radar = report.radar_data or []

    # 模块得分按值升序（薄弱在前）
    weak_modules = [
        f"{item.module}（{item.value:.0f}%）"
        for item in sorted(radar, key=lambda x: x.value)[:2]
        if item.value < 60
    ]

    # 最近答题：取 5 条，统计正确率
    recent_events = get_answer_events(
        user_id, limit=10, database_path=database_path
    ).events
    recent_graded = [e for e in recent_events if e.is_correct is not None][:5]
    recent_correct = sum(1 for e in recent_graded if e.is_correct)
    recent_accuracy = (
        f"{recent_correct}/{len(recent_graded)}" if recent_graded else "暂无"
    )

    # 最近问答话题
    recent_questions = _fetch_recent_user_questions(user_id, database_path, limit=5)

    # 拼 prompt
    parts = [
        f"已掌握节点 {summary.get('mastered_nodes', 0)} 个",
        f"薄弱节点 {summary.get('weak_nodes', 0)} 个",
        f"累计答题 {summary.get('total_answers', 0)} 题",
        f"整体正确率 {int((summary.get('overall_accuracy', 0) or 0) * 100)}%",
    ]
    if weak_modules:
        parts.append("薄弱模块：" + "、".join(weak_modules))
    if recent_graded:
        parts.append(f"最近 {len(recent_graded)} 题答对 {recent_accuracy}")
    if recent_questions:
        sample = " | ".join(q[:30] for q in recent_questions[:3])
        parts.append(f"近期提问：{sample}")

    evidence = "\n".join(parts) or "暂无学习数据"

    prompt = (
        "你是离散数学教学助手的学情分析专家。请根据以下学生学习数据，"
        f"用不超过 {MAX_AI_SUMMARY_CHARS} 个汉字给出一句学情分析，"
        "指出最主要的薄弱点和下一步建议，不要分点，不要客套。\n\n"
        f"学情数据：\n{evidence}\n\n学情分析："
    )

    client = llm or OpenAICompatibleLLM()
    answer = client.generate([
        {"role": "system", "content": "你是离散数学教学助手，负责简洁的学情总结。"},
        {"role": "user", "content": prompt},
    ])
    summary_text = (answer or "").strip().splitlines()[0].strip()
    if not summary_text:
        return "暂无足够学情数据。"
    # 截断到 50 字
    if len(summary_text) > MAX_AI_SUMMARY_CHARS:
        summary_text = summary_text[:MAX_AI_SUMMARY_CHARS].rstrip("，。,. ") + "。"
    return summary_text


def build_agent_learning_context(
    user_id: int,
    database_path: str | Path | None = None,
) -> str:
    """Build a compact, read-only learning summary for prompt personalization.

    Objective accuracy comes exclusively from graded answer evidence. Chat
    activity is represented only as recent attention or repeated questions and
    never changes mastery or accuracy.
    """

    report = get_learning_report(user_id, database_path)
    insights = report.node_insights
    lines: list[str] = []

    def add_nodes(label: str, node_ids: list[str]) -> None:
        if node_ids:
            lines.append(
                f"{label}：{'、'.join(node_ids[:AGENT_CONTEXT_ITEMS_PER_SECTION])}"
            )

    add_nodes("薄弱知识点", report.weak_nodes)
    add_nodes("理解中", report.understanding_nodes)
    add_nodes("已掌握", report.mastered_nodes)
    add_nodes("近期关注", report.recent_chat_nodes)

    repeated_nodes = [
        item.node_id
        for item in sorted(
            (item for item in insights if item.repeated_chat_count > 0),
            key=lambda item: item.last_chat_at.timestamp() if item.last_chat_at else 0,
            reverse=True,
        )
    ]
    add_nodes("近期重复追问", repeated_nodes)

    module_evidence: dict[str, list[int]] = {}
    for insight in insights:
        if insight.graded_question_count <= 0:
            continue
        totals = module_evidence.setdefault(insight.module, [0, 0])
        totals[0] += insight.correct_count
        totals[1] += insight.graded_question_count
    for module, (correct_count, graded_count) in list(module_evidence.items())[
        :AGENT_CONTEXT_ITEMS_PER_SECTION
    ]:
        accuracy = round(correct_count / graded_count * 100)
        lines.append(f"{module}已判定做题正确率：{accuracy}%（{graded_count}题）")

    if not lines:
        return ""
    context = "\n".join(["【当前学生学情】", *lines])
    if len(context) <= AGENT_CONTEXT_MAX_CHARS:
        return context
    return f"{context[: AGENT_CONTEXT_MAX_CHARS - 1]}…"
