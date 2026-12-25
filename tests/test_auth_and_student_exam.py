"""Authentication, additive user migration and student exam API tests."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.auth.router import router as auth_router
from backend.learning.database import connection_scope, init_database
from backend.learning.router import router as learning_router
from backend.learning.service import create_user
from backend.management.class_service import create_class, join_class
from backend.management.exam_service import generate_exam, submit_exam
from backend.management.models import SubmittedAnswer
from backend.management.router import router as management_router


@pytest.fixture
def client_and_database(tmp_path, monkeypatch):
    database_path = tmp_path / "auth-exam.db"
    monkeypatch.setenv("LEARNING_DB_PATH", str(database_path))
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-only-secret-with-sufficient-entropy")
    monkeypatch.setenv("AUTH_JWT_EXPIRE_MINUTES", "60")
    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(learning_router)
    app.include_router(management_router)
    return TestClient(app), database_path


def register(client: TestClient, username: str, role: str = "student"):
    return client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "123456",
            "name": f"{username}姓名",
            "role": role,
        },
    )


def test_student_and_teacher_registration_and_admin_rejection(client_and_database):
    client, _ = client_and_database
    student = register(client, "student-one")
    teacher = register(client, "teacher-one", "teacher")
    admin = register(client, "admin-one", "admin")

    assert student.status_code == 200
    assert student.json()["user"]["role"] == "student"
    assert student.json()["user"]["class_id"] is None
    assert student.json()["token"]
    assert teacher.status_code == 200
    assert teacher.json()["user"]["role"] == "teacher"
    assert admin.status_code == 422


def test_duplicate_username_and_password_hash_storage(client_and_database):
    client, database_path = client_and_database
    assert register(client, "unique-user").status_code == 200
    duplicate = register(client, "unique-user")
    assert duplicate.status_code == 409

    with connection_scope(database_path) as connection:
        row = connection.execute(
            "SELECT password_hash FROM users WHERE username = ?", ("unique-user",)
        ).fetchone()
    assert row["password_hash"] != "123456"
    assert row["password_hash"].startswith("$2")


def test_login_and_me_success_and_unauthorized_cases(client_and_database):
    client, _ = client_and_database
    registered = register(client, "login-user")
    login = client.post(
        "/api/auth/login", json={"username": "login-user", "password": "123456"}
    )
    wrong_password = client.post(
        "/api/auth/login", json={"username": "login-user", "password": "bad-password"}
    )
    missing_user = client.post(
        "/api/auth/login", json={"username": "missing", "password": "123456"}
    )

    assert login.status_code == 200
    assert login.json()["user"] == registered.json()["user"]
    assert wrong_password.status_code == 401
    assert missing_user.status_code == 401

    valid_me = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {login.json()['token']}"}
    )
    invalid_me = client.get(
        "/api/auth/me", headers={"Authorization": "Bearer invalid-token"}
    )
    missing_me = client.get("/api/auth/me")
    assert valid_me.status_code == 200
    assert valid_me.json()["username"] == "login-user"
    assert invalid_me.status_code == 401
    assert missing_me.status_code == 401


def test_existing_users_table_is_migrated_without_rebuilding(tmp_path):
    database_path = tmp_path / "legacy.db"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            class_id INTEGER
        )
        """
    )
    connection.execute(
        "INSERT INTO users (name, role, class_id) VALUES ('旧学生', 'student', NULL)"
    )
    connection.commit()
    connection.close()

    init_database(database_path)
    with connection_scope(database_path) as connection:
        columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(users)")
        }
        old_user = connection.execute("SELECT * FROM users WHERE id = 1").fetchone()
    assert {"username", "password_hash"} <= set(columns)
    assert columns["username"]["notnull"] == 0
    assert columns["password_hash"]["notnull"] == 0
    assert old_user["name"] == "旧学生"
    assert old_user["username"] is None
    assert old_user["password_hash"] is None


def test_student_exam_list_submission_state_and_safe_detail(
    client_and_database, monkeypatch
):
    client, database_path = client_and_database
    teacher = register(client, "exam-teacher", "teacher").json()
    student = register(client, "exam-student").json()
    teacher_id = teacher["user"]["user_id"]
    student_id = student["user"]["user_id"]
    with connection_scope(database_path) as connection:
        connection.execute(
            "UPDATE users SET teacher_status = 'approved' WHERE id = ?", (teacher_id,)
        )
    student_headers = {"Authorization": f"Bearer {student['token']}"}
    class_info = create_class(teacher_id, "认证考试班", database_path)
    join_class(student_id, class_info.invite_code, database_path)

    monkeypatch.setattr(
        "backend.management.exam_service.recommend_exam_questions",
        lambda node_ids, count, question_types: [
            {
                "node_id": "pl_03_01",
                "type": "选择题",
                "content": "测试题目",
                "answer": "A",
            }
        ],
    )
    exam = generate_exam(
        teacher_id,
        class_info.class_id,
        "学生端考试",
        ["pl_03_01"],
        1,
        database_path,
    )

    before = client.get(f"/api/exam/student/{student_id}", headers=student_headers)
    assert before.status_code == 200
    assert before.json()[0]["exam_id"] == exam.exam_id
    assert before.json()[0]["submitted"] is False

    detail = client.get(f"/api/exam/{exam.exam_id}", headers=student_headers)
    assert detail.status_code == 200
    assert detail.json()["questions"]
    assert "answer" not in detail.json()["questions"][0]
    assert "grading_mode" not in detail.json()["questions"][0]

    submit_exam(
        exam.exam_id,
        student_id,
        [SubmittedAnswer(question_id=exam.questions[0].question_id, answer="A")],
        database_path,
    )
    after = client.get(f"/api/exam/student/{student_id}", headers=student_headers)
    assert after.status_code == 200
    assert after.json()[0]["submitted"] is True

    report_url = f"/api/class/{class_info.class_id}/students/{student_id}/report"
    teacher_headers = {"Authorization": f"Bearer {teacher['token']}"}
    attempts = client.get(report_url, headers=teacher_headers).json()["answer_events"]
    assert len(attempts) == 1
    assert attempts[0]["question_content"] == "测试题目"
    assert attempts[0]["exam_title"] == "学生端考试"
    assert attempts[0]["is_correct"] is True

    # 换班后，新班的教师看不到旧班级考试原题。
    other = register(client, "other-exam-teacher", "teacher").json()
    other_id = other["user"]["user_id"]
    with connection_scope(database_path) as connection:
        connection.execute("UPDATE users SET teacher_status = 'approved' WHERE id = ?", (other_id,))
    other_class = create_class(other_id, "新考试班", database_path)
    with connection_scope(database_path) as connection:
        connection.execute("UPDATE users SET class_id = ? WHERE id = ?", (other_class.class_id, student_id))
    new_report = client.get(
        f"/api/class/{other_class.class_id}/students/{student_id}/report",
        headers={"Authorization": f"Bearer {other['token']}"},
    )
    assert new_report.status_code == 200
    assert new_report.json()["answer_events"] == []


def test_teacher_can_filter_student_attempts_and_read_original_questions(client_and_database, monkeypatch):
    client, database_path = client_and_database
    teacher = register(client, "attempt-teacher", "teacher").json()
    student = register(client, "attempt-student").json()
    teacher_id = teacher["user"]["user_id"]
    student_id = student["user"]["user_id"]
    with connection_scope(database_path) as connection:
        connection.execute("UPDATE users SET teacher_status = 'approved' WHERE id = ?", (teacher_id,))
        # 模拟升级前的数据库，验证新增表由初始化补建。
        connection.execute("DROP TABLE answer_question_snapshots")
        connection.execute("PRAGMA user_version = 1")
    classroom = create_class(teacher_id, "练习班", database_path)
    join_class(student_id, classroom.invite_code, database_path)
    student_headers = {"Authorization": f"Bearer {student['token']}"}
    teacher_headers = {"Authorization": f"Bearer {teacher['token']}"}
    monkeypatch.setattr("backend.practice.router.parse_quiz_bank_md", lambda: [])
    monkeypatch.setattr("backend.practice.router.load_teacher_fill_questions", lambda: [])
    monkeypatch.setattr(
        "backend.practice.router._load_teacher_exams",
        lambda: [{"id": 1, "fill": [{"q": "原填空题", "a": "12"}]}],
    )
    base = {"user_id": student_id, "module": "命题逻辑", "node_id": "pl_02_02"}
    fill = {"question_id": "e1_fill_1", "question_type": "fill", "is_correct": False, "answer_text": "11"}
    choice = {
        "question_id": "fallback-choice",
        "question_type": "single",
        "is_correct": False,
        "answer_text": "B. 第二项",
        "question_snapshot": {
            "content": "学生做题时的题干",
            "options": ["第一项", "第二项"],
            "correct_answer": "第一项",
        },
    }
    event_url = "/api/learning/events"
    assert client.post(event_url, json={**base, **choice}).status_code == 401
    assert client.post(event_url, json={**base, **choice}, headers=teacher_headers).status_code == 403
    assert client.post(event_url, json={**base, **fill}, headers=student_headers).status_code == 200
    assert client.post(event_url, json={**base, **choice}, headers=student_headers).status_code == 200
    assert client.post(
        event_url, json={**base, **fill, "is_correct": None}, headers=student_headers
    ).status_code == 200
    path = f"/api/class/{classroom.class_id}/students/{student_id}/report"
    assert client.get(path, headers=student_headers).status_code == 403
    wrong = client.get(path, params={"wrong_only": True}, headers=teacher_headers).json()
    assert wrong["answer_event_total"] == 2
    latest, previous = wrong["answer_events"]
    assert latest["question_content"] == "学生做题时的题干"
    assert latest["question_options"] == ["第一项", "第二项"]
    assert latest["correct_answer"] == "第一项"
    assert latest["answer_text"] == "B. 第二项"
    assert previous["question_content"] == "原填空题"
    assert previous["correct_answer"] == "12"
    assert client.get(path, headers=teacher_headers).json()["answer_event_total"] == 3
    page = client.get(path, params={"event_offset": 1, "wrong_only": True}, headers=teacher_headers).json()
    assert page["answer_events"] == [previous]


def test_student_exam_list_validates_self_and_student_role(client_and_database):
    client, database_path = client_and_database
    teacher = register(client, "exam-role-teacher", "teacher").json()
    teacher_id = teacher["user"]["user_id"]
    headers = {"Authorization": f"Bearer {teacher['token']}"}
    missing = client.get("/api/exam/student/999999", headers=headers)
    wrong_role = client.get(f"/api/exam/student/{teacher_id}", headers=headers)
    # 先按 token 校验收口，再进入 service 的角色校验：非本人查他人一律 403。
    assert missing.status_code == 403
    assert wrong_role.status_code == 403
