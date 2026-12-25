"""Class membership and aggregate learning-report services."""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import string
from pathlib import Path

from backend.learning.database import connection_scope, init_database
from backend.learning.models import LearningReport
from backend.learning.service import (
    MODULE_PREFIXES,
    build_learning_reports,
    get_answer_events,
)
from backend.management.auth import (
    require_class,
    require_class_manager,
    require_teacher_or_admin,
    require_user,
)
from backend.management.exceptions import ConflictError, ResourceNotFoundError
from backend.management.models import (
    ClassInfo,
    ClassJoinResponse,
    ClassReportResponse,
    ClassStudent,
    ClassStudentAnswerEvent,
    ClassStudentDetailResponse,
    ClassStudentExamRecord,
    ClassStudentsResponse,
    LearningSummary,
    WeakNodeFrequency,
)

logger = logging.getLogger(__name__)


def _generate_invite_code(connection, length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        code = "".join(secrets.choice(alphabet) for _ in range(length))
        if connection.execute(
            "SELECT 1 FROM classes WHERE invite_code = ?", (code,)
        ).fetchone() is None:
            return code
    raise ConflictError("邀请码生成冲突，请重试")


def create_class(teacher_id: int, name: str, database_path=None) -> ClassInfo:
    init_database(database_path)
    with connection_scope(database_path) as connection:
        teacher = require_user(connection, teacher_id)
        require_teacher_or_admin(teacher)
        invite_code = _generate_invite_code(connection)
        cursor = connection.execute(
            "INSERT INTO classes (name, invite_code, teacher_id) VALUES (?, ?, ?)",
            (name.strip(), invite_code, teacher_id),
        )
        return ClassInfo(
            class_id=int(cursor.lastrowid),
            name=name.strip(),
            invite_code=invite_code,
            teacher_id=teacher_id,
        )


def join_class(user_id: int, invite_code: str, database_path=None) -> ClassJoinResponse:
    init_database(database_path)
    with connection_scope(database_path) as connection:
        user = require_user(connection, user_id)
        if user["role"] != "student":
            raise ConflictError("只有 student 用户可以加入班级")
        class_row = connection.execute(
            "SELECT * FROM classes WHERE invite_code = ?", (invite_code.strip().upper(),)
        ).fetchone()
        if class_row is None:
            raise ResourceNotFoundError("邀请码对应的班级不存在")
        already_joined = user["class_id"] == class_row["id"]
        if user["class_id"] is not None and not already_joined:
            raise ConflictError("用户已经加入其他班级")
        if not already_joined:
            connection.execute(
                "UPDATE users SET class_id = ? WHERE id = ?", (class_row["id"], user_id)
            )
        return ClassJoinResponse(
            message="已经在该班级中" if already_joined else "加入班级成功",
            class_info=ClassInfo(
                class_id=class_row["id"],
                name=class_row["name"],
                invite_code=class_row["invite_code"],
                teacher_id=class_row["teacher_id"],
            ),
            already_joined=already_joined,
        )


def _student_items(
    connection: sqlite3.Connection, class_id: int
) -> tuple[dict, list[ClassStudent], list[LearningReport]]:
    """在**调用方给的**连接上取花名册与每人的学情报告。

    Return the roster plus the reports it was built from.

    The reports come back out because ``get_class_report`` needs the same ones;
    it used to call ``get_learning_report`` a second time for every student.

    报告走一次批量取数（``build_learning_reports``），所以这里的库操作数与班级人数无关
    —— 原来是一个学生一条连接、六条查询地串行跑，32 人的班 >20 秒。
    ``include_details=False``：班级页只读 summary / radar_data / weak_nodes，
    每人一两百个知识点的明细不必构造也不必留着。

    连接由调用方掌控，好让「取花名册 → 算报告 → 班级聚合」走同一条连接。
    """

    class_row = require_class(connection, class_id)
    users = connection.execute(
        "SELECT id, name, role FROM users WHERE class_id = ? AND role = 'student' ORDER BY id",
        (class_id,),
    ).fetchall()
    reports_by_user = build_learning_reports(
        connection,
        [user["id"] for user in users],
        include_details=False,
    )
    # 按 users 的顺序取回来 —— 报告字典的顺序不保证，学生列表的顺序必须稳定。
    reports = [reports_by_user[user["id"]] for user in users]
    students = [
        ClassStudent(
            user_id=user["id"],
            name=user["name"],
            role=user["role"],
            learning_summary=LearningSummary(**report.summary),
        )
        for user, report in zip(users, reports)
    ]
    return dict(class_row), students, reports


def get_class_students(requester_id: int, class_id: int, database_path=None):
    init_database(database_path)
    require_class_manager(requester_id, class_id, database_path)
    with connection_scope(database_path) as connection:
        class_row, students, _reports = _student_items(connection, class_id)
    return ClassStudentsResponse(
        class_id=class_id, name=class_row["name"], students=students
    )


def get_class_report(requester_id: int, class_id: int, database_path=None):
    init_database(database_path)
    require_class_manager(requester_id, class_id, database_path)
    with connection_scope(database_path) as connection:
        class_row, students, reports = _student_items(connection, class_id)
        correct_row = connection.execute(
            """
            SELECT COALESCE(SUM(n.correct_count), 0) AS correct
            FROM node_mastery n JOIN users u ON u.id = n.user_id
            WHERE u.class_id = ? AND u.role = 'student'
            """,
            (class_id,),
        ).fetchone()
    radar_data = []
    for index, module_name in enumerate(MODULE_PREFIXES.values()):
        levels = [report.radar_data[index].average_level for report in reports]
        average_level = sum(levels) / len(levels) if levels else 0.0
        from backend.learning.models import RadarModule

        radar_data.append(
            RadarModule(
                module=module_name,
                average_level=round(average_level, 2),
                value=round(average_level / 4 * 100, 2),
                practiced_nodes=sum(report.radar_data[index].practiced_nodes for report in reports),
            )
        )

    total_answers = sum(int(report.summary["total_answers"]) for report in reports)
    weak_counts: dict[str, int] = {}
    for report in reports:
        for node_id in report.weak_nodes:
            weak_counts[node_id] = weak_counts.get(node_id, 0) + 1
    weak_nodes = [
        WeakNodeFrequency(node_id=node_id, student_count=count)
        for node_id, count in sorted(weak_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    return ClassReportResponse(
        class_id=class_id,
        class_name=class_row["name"],
        student_count=len(students),
        radar_data=radar_data,
        overall_accuracy=round(correct_row["correct"] / total_answers, 4) if total_answers else 0.0,
        weak_nodes=weak_nodes,
        students=students,
    )


def _enrich_answer_events(events, class_id: int, database_path=None):
    """优先读取提交时的题目，旧记录按题号查找。"""
    if not events:
        return []

    event_ids = [event.event_id for event in events]
    exam_ids = sorted(
        {
            int(event.question_id)
            for event in events
            if event.question_type == "exam" and str(event.question_id).isdigit()
        }
    )
    exam_index: dict[int, dict] = {}
    with connection_scope(database_path) as connection:
        placeholders = ", ".join("?" for _ in event_ids)
        snapshot_rows = connection.execute(
            f"""
            SELECT event_id, content, options_json, correct_answer AS answer
            FROM answer_question_snapshots
            WHERE event_id IN ({placeholders})
            """,
            event_ids,
        ).fetchall()
        if exam_ids:
            placeholders = ", ".join("?" for _ in exam_ids)
            rows = connection.execute(
                f"""
                SELECT q.id AS id,
                       q.content AS content,
                       q.answer AS answer,
                       e.title AS exam_title
                FROM exam_questions q
                JOIN exams e ON e.id = q.exam_id
                WHERE e.class_id = ? AND q.id IN ({placeholders})
                """,
                [class_id, *exam_ids],
            ).fetchall()
            exam_index = {int(row["id"]): dict(row) for row in rows}

    snapshots = {row["event_id"]: row for row in snapshot_rows}
    practice_index = {}
    if any(event.question_type != "exam" and event.event_id not in snapshots for event in events):
        try:
            from backend.practice.router import build_practice_question_index

            practice_index = build_practice_question_index()
        except Exception:
            logger.exception("历史练习题库读取失败")

    enriched = []
    for event in events:
        info = None
        exam_title = None
        options = []
        if event.question_type == "exam":
            source = "exam"
            if str(event.question_id).isdigit():
                info = exam_index.get(int(event.question_id))
                if info:
                    exam_title = info["exam_title"]
        else:
            source = "practice"
            info = snapshots.get(event.event_id)
            if info is not None:
                options = json.loads(info["options_json"])
            else:
                info = practice_index.get(event.question_id)
        enriched.append(
            ClassStudentAnswerEvent(
                **event.model_dump(),
                question_content=info["content"] if info else None,
                correct_answer=info["answer"] if info else None,
                question_options=options,
                question_source=source,
                exam_title=exam_title,
            )
        )
    return enriched


def get_class_student_detail(
    requester_id: int,
    class_id: int,
    student_id: int,
    *,
    event_limit: int = 20,
    event_offset: int = 0,
    wrong_only: bool = False,
    database_path=None,
) -> ClassStudentDetailResponse:
    """教师点开单个学生：个人学情报告 + 最近做题 + 考试记录。

    权限是两层：
    1. ``require_class_manager``：只有该班老师或 admin 能看；
    2. 再校验目标学生**确实在这个班**——老师名下有多个班时，不能拿 A 班的
       class_id 去读 B 班学生的数据。

    报告复用 ``build_learning_reports``（与班级页、学生本人同一段组装代码），
    所以教师看到的数字与学生本人看到的一致，不会出现两套算法。
    """

    init_database(database_path)
    require_class_manager(requester_id, class_id, database_path)
    limit = max(1, min(int(event_limit), 50))
    with connection_scope(database_path) as connection:
        class_row = require_class(connection, class_id)
        student = require_user(connection, student_id)
        if student["role"] != "student" or student["class_id"] != class_id:
            raise ResourceNotFoundError("该学生不在本班级")
        report = build_learning_reports(
            connection, [student_id], include_details=True
        )[student_id]
        exam_rows = connection.execute(
            """
            SELECT e.id AS exam_id,
                   e.title AS title,
                   e.total_score AS exam_total,
                   s.total_score AS score,
                   s.status AS status,
                   s.submitted_at AS submitted_at
            FROM exam_submissions s
            JOIN exams e ON e.id = s.exam_id
            WHERE s.user_id = ? AND e.class_id = ?
            ORDER BY s.submitted_at DESC, s.id DESC
            LIMIT 10
            """,
            (student_id, class_id),
        ).fetchall()

    events = get_answer_events(
        student_id,
        limit=limit,
        offset=event_offset,
        wrong_only=wrong_only,
        exam_class_id=class_id,
        database_path=database_path,
    )
    answer_events = _enrich_answer_events(events.events, class_id, database_path)
    summary = LearningSummary(
        practiced_nodes=int(report.summary.get("practiced_nodes", 0)),
        mastered_nodes=int(report.summary.get("mastered_nodes", 0)),
        weak_nodes=int(report.summary.get("weak_nodes", 0)),
        total_answers=int(report.summary.get("total_answers", 0)),
        overall_accuracy=float(report.summary.get("overall_accuracy", 0.0)),
    )
    return ClassStudentDetailResponse(
        class_id=class_id,
        class_name=class_row["name"],
        student=ClassStudent(
            user_id=student["id"],
            name=student["name"],
            role=student["role"],
            learning_summary=summary,
        ),
        report=report,
        answer_events=answer_events,
        answer_event_total=events.total,
        exam_results=[
            ClassStudentExamRecord(
                exam_id=row["exam_id"],
                title=row["title"],
                score=row["score"],
                total_score=row["exam_total"],
                status=row["status"],
                submitted_at=row["submitted_at"],
            )
            for row in exam_rows
        ],
    )
