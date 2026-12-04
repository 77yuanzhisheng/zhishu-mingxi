"""Join textbook knowledge points to platform nodes and training question metadata."""

from collections import Counter, defaultdict

from backend.kb.recommender import get_recommender
from backend.kb.structured import get_structured_questions
from backend.learning.service import MODULES


def build_section_learning_mapping(chapter, section, legacy_points, textbook_mapping, platform_modules):
    platform_nodes = {}
    for module in platform_modules:
        name = module["name"]
        platform_nodes[module["id"]] = ("module", name, [])
        for concept in module["children"]:
            concept_id = concept["node_id"]
            leaf_ids = [item["node_id"] for item in concept["items"]]
            platform_nodes[concept_id] = ("concept", name, [concept_id, *leaf_ids])
            for leaf_id in leaf_ids:
                platform_nodes[leaf_id] = ("leaf", name, [leaf_id])

    teacher_questions = defaultdict(list)
    for question in get_structured_questions(limit=None)["questions"]:
        teacher_questions[question["node_id"]].append({
            "question_id": question["id"],
            "type": question["type"],
            "mapping_kind": question["node_mapping_kind"],
        })

    recommender = get_recommender()
    exercises = defaultdict(list)
    for question in section["exercises"]:
        exercises[question["point_id"]].append(question)

    knowledge_points = []
    for kp in section["kps"]:
        previous = legacy_points.get(kp["id"])
        candidate = textbook_mapping.get(kp["id"], {})
        mapping_status = "unmapped"
        mapping = {}
        if candidate:
            if previous == (section["id"], kp["title"]):
                mapping = candidate
                mapping_status = "legacy_match"
            else:
                mapping_status = "needs_review"
        node_id = mapping.get("platform_node_id")
        scope, module, question_node_ids = platform_nodes.get(node_id, ("unmapped", None, []))
        question_nodes = []
        for question_node_id in question_node_ids:
            difficulty_counts = Counter(
                question["difficulty"]
                for question in recommender.questions_for_node(question_node_id)
            )
            question_nodes.append({
                "node_id": question_node_id,
                "association": "direct" if question_node_id == node_id else "concept_candidate",
                "recommended_bank_difficulty_counts": dict(sorted(difficulty_counts.items())),
                "teacher_questions": teacher_questions.get(question_node_id, []),
            })
        knowledge_points.append({
            "kp_id": kp["id"],
            "title": kp["title"],
            "points": kp["points"],
            "textbook_exercises": sorted(
                (question for point in kp["points"] for question in exercises.pop(point["id"], [])),
                key=lambda question: question["position"],
            ),
            "platform_node_id": node_id,
            "platform_module": module,
            "mapping_status": mapping_status,
            "mapping_scope": scope,
            "mapping_kind": mapping.get("kind"),
            "ability_module": module if scope in ("concept", "leaf") and module in MODULES else None,
            "question_nodes": question_nodes,
        })

    return {
        "chapter_id": chapter["id"],
        "chapter_title": chapter["title"],
        "section_id": section["id"],
        "section_title": section["title"],
        "knowledge_points": knowledge_points,
        "unmapped_textbook_exercises": [question for group in exercises.values() for question in group],
    }
