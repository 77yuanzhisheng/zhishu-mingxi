import asyncio

import pytest
from fastapi import HTTPException

from backend.kb.router import (
    get_knowledge_graph,
    get_node_textbook_mapping,
    get_textbook_learning_mapping,
)
from backend.kb.structured import get_structured_questions


def test_knowledge_graph_exposes_chapters_dependencies_and_stats():
    graph = asyncio.run(get_knowledge_graph())

    modules = graph["modules"]
    dependencies = graph["dependencies"]
    stats = graph["stats"]
    module_ids = {module["node_id"] for module in modules}

    assert stats["module_count"] == len(modules)
    assert stats["chapter_count"] == sum(len(module["children"]) for module in modules)
    assert stats["knowledge_point_count"] == sum(
        len(chapter["items"])
        for module in modules
        for chapter in module["children"]
    )
    assert stats["dependency_count"] == len(dependencies)
    assert dependencies
    assert all(edge["source"] in module_ids for edge in dependencies)
    assert all(edge["target"] in module_ids for edge in dependencies)

    for module_index, module in enumerate(modules, 1):
        assert module["chapter"] == f"第{module_index}章"
        assert module["chapter_count"] == len(module["children"])
        for chapter_index, chapter in enumerate(module["children"], 1):
            assert chapter["type"] == "chapter"
            assert chapter["chapter"] == f"{module_index}.{chapter_index}"
            assert chapter["chapter_title"].startswith(chapter["chapter"])
            assert chapter["parent_node_id"] == module["node_id"]
            assert chapter["item_count"] == len(chapter["items"])
            for item in chapter["items"]:
                assert item["chapter"] == chapter["chapter"]
                assert item["parent_node_id"] == chapter["node_id"]
                assert item["name"]


def test_node_textbook_mapping_supports_parent_nodes_with_multiple_candidates():
    mapping = asyncio.run(get_node_textbook_mapping("rel_02"))

    assert mapping["found"] is True
    assert mapping["node_id"] == "rel_02"
    assert mapping["kpId"] == "K020401"
    assert mapping["chapterId"] == "C02"
    assert [candidate["kpId"] for candidate in mapping["candidates"]] == [
        "K020401",
        "K020402",
        "K020403",
    ]
    assert {candidate["section"] for candidate in mapping["candidates"]} == {"2.4"}
    assert mapping["kpTitle"] == "自反与反自反"


def test_node_textbook_mapping_keeps_direct_node_behaviour():
    mapping = asyncio.run(get_node_textbook_mapping("rel_02_05"))

    assert mapping["found"] is True
    assert mapping["kpId"] == "K020402"
    assert mapping["kpTitle"] == "对称与反对称"
    assert [candidate["kpId"] for candidate in mapping["candidates"]] == ["K020402"]


def test_textbook_learning_mapping_checks_current_textbook_before_reusing_legacy_ids():
    mapping = asyncio.run(get_textbook_learning_mapping("S0102"))
    assert mapping["chapter_id"] == "C01"
    assert mapping["section_id"] == "S0102"
    points = {point["kp_id"]: point for point in mapping["knowledge_points"]}

    operations = points["K010201"]
    assert operations["platform_node_id"] == "st_02"
    assert operations["mapping_scope"] == "concept"
    assert operations["ability_module"] == "集合论"
    assert "P01020101" in {point["id"] for point in operations["points"]}
    assert operations["textbook_exercises"]
    assert {exercise["level"] for exercise in operations["textbook_exercises"]} <= {"基础", "进阶", "挑战"}
    assert mapping["unmapped_textbook_exercises"] == []
    question_nodes = {node["node_id"]: node for node in operations["question_nodes"]}
    assert question_nodes["st_02"]["association"] == "direct"
    assert question_nodes["st_02_01"]["association"] == "concept_candidate"
    assert question_nodes["st_02_01"]["recommended_bank_difficulty_counts"] == {1: 1}

    renamed = points["K010202"]
    assert renamed["title"] == "集族与广义并交"
    assert renamed["mapping_status"] == "needs_review"
    assert renamed["platform_node_id"] is None

    section = asyncio.run(get_textbook_learning_mapping("S0104"))
    fallback = next(point for point in section["knowledge_points"] if point["kp_id"] == "K010401")
    assert fallback["mapping_scope"] == "module"
    assert fallback["platform_module"] == "集合论"
    assert fallback["ability_module"] is None
    assert fallback["question_nodes"] == []

    new_points = asyncio.run(get_textbook_learning_mapping("S0103"))["knowledge_points"]
    new_point = next(point for point in new_points if point["kp_id"] == "K010303")
    assert new_point["mapping_status"] == "unmapped"
    assert new_point["platform_node_id"] is None


def test_textbook_learning_mapping_and_structured_bank_share_question_node_ids():
    mapping = asyncio.run(get_textbook_learning_mapping("S0204"))
    symmetry = next(point for point in mapping["knowledge_points"] if point["kp_id"] == "K020402")
    assert symmetry["mapping_scope"] == "leaf"
    node, = symmetry["question_nodes"]
    assert node["node_id"] == "rel_02_05"
    assert node["association"] == "direct"
    assert "e1_proof_1" in {question["question_id"] for question in node["teacher_questions"]}

    by_node = get_structured_questions(type="proof", kp="rel_02_05")["questions"]
    question = next(item for item in by_node if item["id"] == "e1_proof_1")
    assert question["node_id"] == node["node_id"]
    assert question["kp"] == "relation"
    assert question["node_mapping_kind"] == "keyword"
    by_rubric = get_structured_questions(type="proof", kp="relation")["questions"]
    assert question in by_rubric


def test_textbook_learning_mapping_returns_404_for_unknown_section():
    with pytest.raises(HTTPException) as error:
        asyncio.run(get_textbook_learning_mapping("S9999"))
    assert error.value.status_code == 404
