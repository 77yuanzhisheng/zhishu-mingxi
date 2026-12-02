from __future__ import annotations

from typing import Any

from algorithm_tools.common import tool_response


def _normalize_matrix(matrix: list[list[Any]]) -> list[list[int]]:
    if not matrix:
        raise ValueError("matrix must not be empty")

    size = len(matrix)
    normalized: list[list[int]] = []

    for row in matrix:
        if len(row) != size:
            raise ValueError("matrix must be a square matrix")

        normalized_row: list[int] = []
        for value in row:
            if isinstance(value, bool):
                normalized_row.append(int(value))
            elif value in (0, 1):
                normalized_row.append(value)
            else:
                raise ValueError("matrix values must be 0/1 or true/false")
        normalized.append(normalized_row)

    return normalized


def is_reflexive(matrix: list[list[Any]]) -> bool:
    normalized = _normalize_matrix(matrix)
    return all(normalized[i][i] == 1 for i in range(len(normalized)))


def is_irreflexive(matrix: list[list[Any]]) -> bool:
    normalized = _normalize_matrix(matrix)
    return all(normalized[i][i] == 0 for i in range(len(normalized)))


def is_symmetric(matrix: list[list[Any]]) -> bool:
    normalized = _normalize_matrix(matrix)
    size = len(normalized)
    return all(normalized[i][j] == normalized[j][i] for i in range(size) for j in range(size))


def is_antisymmetric(matrix: list[list[Any]]) -> bool:
    normalized = _normalize_matrix(matrix)
    size = len(normalized)
    return all(
        normalized[i][j] == 0 or normalized[j][i] == 0
        for i in range(size)
        for j in range(size)
        if i != j
    )


def is_transitive(matrix: list[list[Any]]) -> bool:
    normalized = _normalize_matrix(matrix)
    size = len(normalized)

    for i in range(size):
        for j in range(size):
            if normalized[i][j] == 0:
                continue
            for k in range(size):
                if normalized[j][k] == 1 and normalized[i][k] == 0:
                    return False
    return True


def analyze_relation(matrix: list[list[Any]]) -> dict[str, bool]:
    normalized = _normalize_matrix(matrix)

    return {
        "reflexive": is_reflexive(normalized),
        "irreflexive": is_irreflexive(normalized),
        "symmetric": is_symmetric(normalized),
        "antisymmetric": is_antisymmetric(normalized),
        "transitive": is_transitive(normalized),
    }


def calculate_relation_closure(
    matrix: list[list[Any]],
    closure_type: str = "transitive",
    elements: list[Any] | None = None,
) -> dict[str, Any]:
    original = _normalize_matrix(matrix)
    size = len(original)
    labels = list(range(size)) if elements is None else elements
    if len(labels) != size:
        raise ValueError("elements length must match matrix size")
    mode = closure_type.strip().lower()
    aliases = {
        "reflexive": "reflexive",
        "symmetric": "symmetric",
        "transitive": "transitive",
        "equivalence": "equivalence",
    }
    if mode not in aliases:
        raise ValueError("closure_type must be reflexive, symmetric, transitive or equivalence")

    closure = [row[:] for row in original]
    iterations: list[dict[str, Any]] = []

    def add_reflexive_pairs() -> None:
        additions = []
        for i in range(size):
            if not closure[i][i]:
                closure[i][i] = 1
                additions.append([labels[i], labels[i]])
        iterations.append({"operation": "reflexive", "added_pairs": additions})

    def add_symmetric_pairs() -> None:
        additions = []
        for i in range(size):
            for j in range(size):
                if closure[i][j] and not closure[j][i]:
                    closure[j][i] = 1
                    additions.append([labels[j], labels[i]])
        iterations.append({"operation": "symmetric", "added_pairs": additions})

    def add_transitive_pairs() -> None:
        for middle in range(size):
            additions = []
            for source in range(size):
                for target in range(size):
                    if closure[source][middle] and closure[middle][target] and not closure[source][target]:
                        closure[source][target] = 1
                        additions.append([labels[source], labels[target]])
            iterations.append({
                "operation": "transitive",
                "via": labels[middle],
                "added_pairs": additions,
                "matrix": [row[:] for row in closure],
            })

    if mode in {"reflexive", "equivalence"}:
        add_reflexive_pairs()
    if mode in {"symmetric", "equivalence"}:
        add_symmetric_pairs()
    if mode in {"transitive", "equivalence"}:
        add_transitive_pairs()

    added_pairs = [
        [labels[i], labels[j]]
        for i in range(size)
        for j in range(size)
        if closure[i][j] and not original[i][j]
    ]
    closure_pairs = [
        [labels[i], labels[j]]
        for i in range(size)
        for j in range(size)
        if closure[i][j]
    ]
    result = {
        "closure_type": mode,
        "elements": labels,
        "original_matrix": original,
        "closure_matrix": closure,
        "added_pairs": added_pairs,
        "closure_pairs": closure_pairs,
        "iterations": iterations,
    }
    names = {
        "reflexive": "自反闭包",
        "symmetric": "对称闭包",
        "transitive": "传递闭包",
        "equivalence": "等价闭包",
    }
    steps = [f"读取 {size}×{size} 关系矩阵，并复制为待扩充矩阵。"]
    for iteration in iterations:
        added = iteration["added_pairs"]
        if iteration["operation"] == "transitive":
            steps.append(
                f"以 {iteration['via']} 为中间元素执行 Warshall 更新，新增 {added if added else '无'}。"
            )
        else:
            operation_name = "补齐主对角线" if iteration["operation"] == "reflexive" else "补齐逆序有序对"
            steps.append(f"{operation_name}，新增 {added if added else '无'}。")
    steps.append(f"得到{names[mode]}，共新增 {len(added_pairs)} 个有序对：{added_pairs}。")
    return tool_response(
        result,
        steps,
        "闭包是在包含原关系的前提下，满足指定性质的最小关系；传递闭包采用 Warshall 算法。",
    )
