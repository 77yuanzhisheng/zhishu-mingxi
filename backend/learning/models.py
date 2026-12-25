"""Pydantic request/response and persisted-data models for learning APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


UserRole = Literal["student", "teacher", "admin"]
MessageRole = Literal["user", "assistant", "system"]


class User(BaseModel):
    id: int
    name: str
    role: UserRole
    class_id: int | None = None


class Class(BaseModel):
    id: int
    name: str
    invite_code: str
    teacher_id: int


class Session(BaseModel):
    id: int
    user_id: int
    start_time: datetime


class Message(BaseModel):
    id: int
    session_id: int
    role: MessageRole
    content: str
    node_ids: list[str] = Field(default_factory=list)
    timestamp: datetime


class NodeMastery(BaseModel):
    user_id: int
    node_id: str
    level: int = Field(ge=0, le=4)
    correct_count: int = Field(ge=0)
    total_count: int = Field(ge=0)
    last_practice_time: datetime | None = None


class MasteryUpdateRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {"user_id": 1, "node_id": "pl_02_02", "correct": True}
        }
    )

    user_id: int = Field(gt=0, description="用户 ID")
    node_id: str = Field(min_length=1, max_length=100, description="知识图谱节点 ID")
    correct: bool = Field(description="本次答题是否正确")


class MasteryDetail(NodeMastery):
    accuracy: float = Field(ge=0.0, le=1.0)
    module: str


class MasteryUpdateResponse(BaseModel):
    message: str
    mastery: MasteryDetail


class RadarModule(BaseModel):
    module: str
    average_level: float = Field(ge=0.0, le=4.0)
    value: float = Field(ge=0.0, le=100.0, description="雷达图百分制数值")
    practiced_nodes: int = Field(ge=0)


NodeLearningStatus = Literal["未评估", "理解中", "薄弱", "掌握"]


class NodeLearningEvidence(BaseModel):
    answered_questions: int = Field(ge=0)
    graded_answers: int = Field(ge=0)
    correct_answers: int = Field(ge=0)
    pending_review: int = Field(ge=0)
    chat_interactions: int = Field(ge=0)
    repeated_chat_interactions: int = Field(ge=0)


class NodeLearningInsight(BaseModel):
    node_id: str
    module: str
    status: NodeLearningStatus
    mastery_level: int = Field(ge=0, le=4)
    question_count: int = Field(ge=0)
    graded_question_count: int = Field(ge=0)
    correct_count: int = Field(ge=0)
    pending_review_count: int = Field(ge=0)
    accuracy: float | None = Field(default=None, ge=0.0, le=1.0)
    chat_count: int = Field(ge=0)
    repeated_chat_count: int = Field(ge=0)
    last_chat_at: datetime | None = None
    last_practice_at: datetime | None = None
    last_interaction_at: datetime | None = None
    evidence: NodeLearningEvidence


class LearningReport(BaseModel):
    user_id: int
    node_mastery: list[MasteryDetail]
    weak_nodes: list[str]
    radar_data: list[RadarModule]
    summary: dict[str, int | float]
    node_insights: list[NodeLearningInsight] = Field(default_factory=list)
    understanding_nodes: list[str] = Field(default_factory=list)
    mastered_nodes: list[str] = Field(default_factory=list)
    recent_chat_nodes: list[str] = Field(default_factory=list)


AnswerQuestionType = Literal["single", "fill", "calc", "proof", "exam"]
AbilityLevel = Literal["未评估", "优秀", "良好", "及格", "薄弱"]


class AnswerQuestionSnapshot(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    options: list[Annotated[str, Field(max_length=5000)]] = Field(default_factory=list, max_length=12)
    correct_answer: str = Field(default="", max_length=20000)


class AnswerEventCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "user_id": 3,
                "question_id": "q001",
                "question_type": "single",
                "module": "命题逻辑",
                "node_id": "pl_02_02",
                "is_correct": True,
                "duration_ms": 18300,
                "answer_text": "C",
            }
        }
    )

    user_id: int = Field(gt=0)
    question_id: str = Field(min_length=1, max_length=200)
    question_type: AnswerQuestionType
    module: str = Field(min_length=1, max_length=100)
    node_id: str = Field(min_length=1, max_length=100)
    is_correct: bool | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    answer_text: str = Field(default="", max_length=10000)
    question_snapshot: AnswerQuestionSnapshot | None = None

    @field_validator("question_id", "module", "node_id")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value


class AnswerEvent(BaseModel):
    event_id: int
    user_id: int
    question_id: str
    question_type: AnswerQuestionType
    module: str
    node_id: str
    is_correct: bool | None
    duration_ms: int | None
    answer_text: str
    created_at: datetime


class AnswerEventsResponse(BaseModel):
    events: list[AnswerEvent]
    total: int = Field(ge=0)
    user_id: int


class AbilityModule(BaseModel):
    module: str
    score: float = Field(ge=0, le=100)
    level: AbilityLevel
    mastery_ratio: float = Field(ge=0, le=1)
    accuracy: float = Field(ge=0, le=1)
    practice_score: float = Field(ge=0, le=1)
    question_count: int = Field(default=0, ge=0)
    chat_count: int = Field(default=0, ge=0)


class AbilityRadarItem(BaseModel):
    module: str
    value: float = Field(ge=0, le=100)


class AbilityWeakNode(BaseModel):
    node_id: str
    module: str
    level: int = Field(ge=0, le=4)
    accuracy: float = Field(ge=0, le=1)
    reason: str


class AbilityTrendItem(BaseModel):
    date: str
    practice_count: int = Field(ge=0)
    graded_count: int = Field(ge=0)
    correct_count: int = Field(ge=0)
    accuracy: float | None = Field(default=None, ge=0, le=1)


class AbilityProfile(BaseModel):
    user_id: int
    overall_score: float = Field(ge=0, le=100)
    level: AbilityLevel
    modules: list[AbilityModule]
    radar_data: list[AbilityRadarItem]
    weak_nodes: list[AbilityWeakNode]
    trend: list[AbilityTrendItem]
    calculation_note: str
    node_insights: list[NodeLearningInsight] = Field(default_factory=list)
    understanding_nodes: list[str] = Field(default_factory=list)
    mastered_nodes: list[str] = Field(default_factory=list)
    recent_chat_nodes: list[str] = Field(default_factory=list)
    chat_interaction_count: int = Field(default=0, ge=0)


class CompanionTodayPlan(BaseModel):
    node_id: str
    title: str
    reason: str
    exercise_count: int = Field(ge=0)
    available_question_count: int = Field(ge=0)
    target_accuracy: float = Field(ge=0, le=1)
    available: bool
    accuracy: float | None = Field(default=None, ge=0, le=1)
    recent_practice_count: int = Field(ge=0)
    status: NodeLearningStatus
    path_position: int | None = Field(default=None, ge=1)
    path_total_nodes: int = Field(ge=0)
    path_stage: str | None = None
    path_stage_title: str | None = None


class CompanionWrongItem(BaseModel):
    node_id: str
    title: str
    module: str
    wrong_count: int = Field(ge=1)
    recent_error_at: datetime
    recent_practice_count: int = Field(ge=1)
    accuracy: float = Field(ge=0, le=1)


class CompanionWrongReview(BaseModel):
    count: int = Field(ge=0)
    total_wrong_answers: int = Field(ge=0)
    items: list[CompanionWrongItem]
    empty_message: str


class CompanionDurationAdvice(BaseModel):
    total_minutes: int = Field(ge=0)
    review_minutes: int = Field(ge=0)
    practice_minutes: int = Field(ge=0)
    summary_minutes: int = Field(ge=0)
    min_minutes: int = Field(ge=0)
    max_minutes: int = Field(ge=0)


class CompanionSource(BaseModel):
    learning_profile: bool
    answer_events: bool
    learning_path: bool
    question_bank: bool


class LearningCompanionResponse(BaseModel):
    user_id: int
    today_plan: CompanionTodayPlan
    wrong_review: CompanionWrongReview
    duration_advice: CompanionDurationAdvice
    generated_at: datetime
    source: CompanionSource
