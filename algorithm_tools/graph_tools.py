from __future__ import annotations

from collections import deque
import heapq
import math
from numbers import Real
from typing import Any

from algorithm_tools.common import stable_unique, tool_response, value_key


def _parse_edge(
    edge: Any,
    weighted: bool = False,
    allow_negative: bool = False,
) -> tuple[Any, Any, float]:
    if isinstance(edge, dict):
        source = edge.get("source")
        target = edge.get("target")
        weight = edge.get("weight", 1)
    elif isinstance(edge, (list, tuple)) and len(edge) >= 2:
        source, target = edge[0], edge[1]
        weight = edge[2] if len(edge) >= 3 else 1
    else:
        raise ValueError("each edge must be [source, target, weight?] or an object")
    if source is None or target is None:
        raise ValueError("edge source and target must not be null")
    if weighted:
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight):
            raise ValueError("edge weights must be finite numbers")
        if weight < 0 and not allow_negative:
            raise ValueError("Dijkstra does not support negative edge weights")
    return source, target, float(weight)


def _display_number(value: float) -> int | float:
    return int(value) if value.is_integer() else value


def _display_distance(value: float) -> int | float | None:
    return _display_number(value) if math.isfinite(value) else None


def _weighted_graph(
    edges: list[Any],
    vertices: list[Any] | None,
    required_vertices: list[Any],
    directed: bool,
    allow_negative: bool,
) -> tuple[list[Any], dict[str, Any], list[tuple[str, str, float]]]:
    vertex_values = stable_unique((vertices or []) + required_vertices)
    values_by_key = {value_key(value): value for value in vertex_values}
    parsed_edges: list[tuple[str, str, float]] = []
    for raw_edge in edges:
        source, target, weight = _parse_edge(
            raw_edge,
            weighted=True,
            allow_negative=allow_negative,
        )
        source_key, target_key = value_key(source), value_key(target)
        if source_key not in values_by_key:
            vertex_values.append(source)
            values_by_key[source_key] = source
        if target_key not in values_by_key:
            vertex_values.append(target)
            values_by_key[target_key] = target
        parsed_edges.append((source_key, target_key, weight))
        if not directed:
            parsed_edges.append((target_key, source_key, weight))
    return vertex_values, values_by_key, parsed_edges


def generate_hasse_diagram(
    elements: list[Any],
    relation: list[Any] | None = None,
    matrix: list[list[int | bool]] | None = None,
    relation_type: str = "explicit",
) -> dict[str, Any]:
    vertices = stable_unique(elements)
    if not vertices:
        raise ValueError("elements must not be empty")
    keys = [value_key(vertex) for vertex in vertices]
    index = {key: position for position, key in enumerate(keys)}
    size = len(vertices)
    mode = relation_type.strip().lower()
    supported_modes = {"explicit", "divisibility", "less_equal", "subset"}
    if mode not in supported_modes:
        raise ValueError(
            "relation_type must be explicit, divisibility, less_equal or subset"
        )

    if mode != "explicit" and (relation is not None or matrix is not None):
        raise ValueError("automatic relation modes do not accept relation or matrix")

    if mode == "divisibility":
        if any(
            isinstance(value, bool)
            or not isinstance(value, int)
            or value <= 0
            for value in vertices
        ):
            raise ValueError("divisibility mode requires positive integer elements")
        closure = [
            [target % source == 0 for target in vertices]
            for source in vertices
        ]
    elif mode == "less_equal":
        if any(
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not math.isfinite(float(value))
            for value in vertices
        ):
            raise ValueError("less_equal mode requires finite numeric elements")
        closure = [
            [source <= target for target in vertices]
            for source in vertices
        ]
    elif mode == "subset":
        if any(not isinstance(value, (list, tuple)) for value in vertices):
            raise ValueError("subset mode requires every element to be a JSON array")
        normalized_sets = [
            {value_key(item) for item in value}
            for value in vertices
        ]
        closure = [
            [source.issubset(target) for target in normalized_sets]
            for source in normalized_sets
        ]
    elif matrix is not None:
        if len(matrix) != size or any(len(row) != size for row in matrix):
            raise ValueError("relation matrix size must match elements")
        closure = [[bool(value) for value in row] for row in matrix]
        if any(value not in (0, 1, False, True) for row in matrix for value in row):
            raise ValueError("relation matrix values must be 0/1 or true/false")
    else:
        if relation is None:
            raise ValueError("explicit mode requires relation or matrix")
        closure = [[False] * size for _ in range(size)]
        for pair in relation:
            source, target, _ = _parse_edge(pair)
            source_key, target_key = value_key(source), value_key(target)
            if source_key not in index or target_key not in index:
                raise ValueError("relation pairs may only contain declared elements")
            closure[index[source_key]][index[target_key]] = True

    if not all(closure[i][i] for i in range(size)):
        raise ValueError("relation must be reflexive to define a partial order")
    for i in range(size):
        for j in range(size):
            if i != j and closure[i][j] and closure[j][i]:
                raise ValueError("relation must be antisymmetric to define a partial order")
            for k in range(size):
                if closure[i][j] and closure[j][k] and not closure[i][k]:
                    raise ValueError("relation must be transitive to define a partial order")

    covers: list[tuple[int, int]] = []
    for i in range(size):
        for j in range(size):
            if i == j or not closure[i][j]:
                continue
            if not any(k not in (i, j) and closure[i][k] and closure[k][j] for k in range(size)):
                covers.append((i, j))

    levels = [0] * size
    for _ in range(size):
        changed = False
        for lower, upper in covers:
            if levels[upper] <= levels[lower]:
                levels[upper] = levels[lower] + 1
                changed = True
        if not changed:
            break

    result = {
        "relation_type": mode,
        "relation_pairs": [
            [vertices[i], vertices[j]]
            for i in range(size)
            for j in range(size)
            if closure[i][j]
        ],
        "nodes": [
            {"id": keys[i], "label": str(vertices[i]), "value": vertices[i], "level": levels[i]}
            for i in range(size)
        ],
        "edges": [
            {"source": keys[lower], "target": keys[upper], "relation": "covers"}
            for lower, upper in covers
        ],
        "levels": {
            str(level): [vertices[i] for i in range(size) if levels[i] == level]
            for level in sorted(set(levels))
        },
    }
    steps = [
        (
            "根据元素集合自动构造整除偏序关系。"
            if mode == "divisibility"
            else "根据元素集合自动构造小于等于偏序关系。"
            if mode == "less_equal"
            else "把每个数组视为集合，自动构造子集偏序关系。"
            if mode == "subset"
            else "读取用户提供的有序对或关系矩阵。"
        ),
        "验证关系满足自反性、反对称性和传递性。",
        "删除每个元素到自身的自反边。",
        "删除可经由中间元素推出的传递边，只保留覆盖关系。",
        "按覆盖关系从极小元向上分层，生成节点与边 JSON。",
    ]
    return tool_response(
        result,
        steps,
        "哈斯图仅绘制偏序关系中的覆盖边；自动模式会在元素变化后重新计算全部关系。",
    )


def dijkstra_shortest_path(
    edges: list[Any],
    start: Any,
    end: Any,
    directed: bool = False,
    vertices: list[Any] | None = None,
) -> dict[str, Any]:
    vertex_values = stable_unique((vertices or []) + [start, end])
    values_by_key = {value_key(value): value for value in vertex_values}
    adjacency: dict[str, list[tuple[str, float]]] = {key: [] for key in values_by_key}

    for raw_edge in edges:
        source, target, weight = _parse_edge(raw_edge, weighted=True)
        source_key, target_key = value_key(source), value_key(target)
        values_by_key.setdefault(source_key, source)
        values_by_key.setdefault(target_key, target)
        adjacency.setdefault(source_key, []).append((target_key, weight))
        adjacency.setdefault(target_key, [])
        if not directed:
            adjacency[target_key].append((source_key, weight))

    start_key, end_key = value_key(start), value_key(end)
    distances = {key: math.inf for key in adjacency}
    previous: dict[str, str] = {}
    distances[start_key] = 0.0
    queue: list[tuple[float, str]] = [(0.0, start_key)]
    visited_order: list[str] = []
    iterations: list[dict[str, Any]] = []

    while queue:
        distance, current = heapq.heappop(queue)
        if distance != distances[current]:
            continue
        visited_order.append(current)
        updates: list[dict[str, Any]] = []
        if current == end_key:
            iterations.append({
                "selected": values_by_key[current],
                "distance": _display_number(distance),
                "updates": updates,
            })
            break
        for neighbor, weight in adjacency[current]:
            candidate = distance + weight
            if candidate < distances[neighbor]:
                old_distance = distances[neighbor]
                distances[neighbor] = candidate
                previous[neighbor] = current
                heapq.heappush(queue, (candidate, neighbor))
                updates.append({
                    "vertex": values_by_key[neighbor],
                    "old_distance": _display_distance(old_distance),
                    "new_distance": _display_number(candidate),
                    "predecessor": values_by_key[current],
                })
        iterations.append({
            "selected": values_by_key[current],
            "distance": _display_number(distance),
            "updates": updates,
        })

    reachable = math.isfinite(distances[end_key])
    path_keys: list[str] = []
    if reachable:
        current = end_key
        while True:
            path_keys.append(current)
            if current == start_key:
                break
            current = previous[current]
        path_keys.reverse()

    distance_value: int | float | None = distances[end_key] if reachable else None
    if isinstance(distance_value, float) and distance_value.is_integer():
        distance_value = int(distance_value)
    result = {
        "reachable": reachable,
        "path": [values_by_key[key] for key in path_keys],
        "distance": distance_value,
        "visited_order": [values_by_key[key] for key in visited_order],
        "distances": {
            key: (int(value) if math.isfinite(value) and value.is_integer() else value if math.isfinite(value) else None)
            for key, value in distances.items()
        },
        "iterations": iterations,
    }
    steps = [f"初始化：d({start})=0，其余顶点的暂定距离为 ∞。"]
    for index, iteration in enumerate(iterations, start=1):
        update_text = "；".join(
            f"d({item['vertex']})={item['new_distance']}，前驱={item['predecessor']}"
            for item in iteration["updates"]
        ) or "没有产生更短距离"
        steps.append(
            f"第 {index} 轮选取 {iteration['selected']}（距离 {iteration['distance']}）：{update_text}。"
        )
    steps.append(
        f"回溯前驱得到最短路径 {result['path']}，总距离为 {result['distance']}。"
        if reachable
        else "队列清空后终点距离仍为 ∞，因此终点不可达。"
    )
    return tool_response(result, steps, "Dijkstra 适用于边权非负的有向图或无向图。")


def bellman_ford_shortest_path(
    edges: list[Any],
    start: Any,
    end: Any,
    directed: bool = True,
    vertices: list[Any] | None = None,
) -> dict[str, Any]:
    if start is None or end is None:
        raise ValueError("start and end must not be null")
    vertex_values, values_by_key, parsed_edges = _weighted_graph(
        edges, vertices, [start, end], directed, allow_negative=True
    )
    keys = [value_key(value) for value in vertex_values]
    start_key, end_key = value_key(start), value_key(end)
    distances = {key: math.inf for key in keys}
    distances[start_key] = 0.0
    previous: dict[str, str] = {}
    iterations: list[dict[str, Any]] = []

    for round_number in range(1, len(keys)):
        updates: list[dict[str, Any]] = []
        for source, target, weight in parsed_edges:
            if not math.isfinite(distances[source]):
                continue
            candidate = distances[source] + weight
            if candidate < distances[target]:
                old_distance = distances[target]
                distances[target] = candidate
                previous[target] = source
                updates.append({
                    "source": values_by_key[source],
                    "target": values_by_key[target],
                    "old_distance": _display_distance(old_distance),
                    "new_distance": _display_number(candidate),
                })
        iterations.append({
            "round": round_number,
            "updates": updates,
            "distances": {key: _display_distance(distances[key]) for key in keys},
        })
        if not updates:
            break

    cycle_edges: list[list[Any]] = []
    for source, target, weight in parsed_edges:
        if math.isfinite(distances[source]) and distances[source] + weight < distances[target]:
            cycle_edges.append([values_by_key[source], values_by_key[target]])
    has_negative_cycle = bool(cycle_edges)

    reachable = math.isfinite(distances[end_key]) and not has_negative_cycle
    path_keys: list[str] = []
    if reachable:
        current = end_key
        for _ in range(len(keys) + 1):
            path_keys.append(current)
            if current == start_key:
                break
            if current not in previous:
                path_keys = []
                break
            current = previous[current]
        if path_keys and path_keys[-1] == start_key:
            path_keys.reverse()
        else:
            reachable = False
            path_keys = []

    result = {
        "reachable": reachable,
        "has_negative_cycle": has_negative_cycle,
        "negative_cycle_edges": cycle_edges,
        "path": [values_by_key[key] for key in path_keys],
        "distance": _display_distance(distances[end_key]) if reachable else None,
        "distances": {key: _display_distance(distances[key]) for key in keys},
        "iterations": iterations,
    }
    steps = [f"初始化：d({start})=0，其余顶点距离为 ∞。"]
    for iteration in iterations:
        update_text = "；".join(
            f"{item['source']}→{item['target']}：{item['old_distance'] if item['old_distance'] is not None else '∞'}→{item['new_distance']}"
            for item in iteration["updates"]
        ) or "没有边可继续松弛，提前结束"
        steps.append(f"第 {iteration['round']} 轮遍历全部边：{update_text}。")
    if has_negative_cycle:
        steps.append(f"额外检查仍可松弛的边 {cycle_edges}，判定存在从起点可达的负权回路。")
    elif reachable:
        steps.append(f"回溯前驱得到最短路径 {result['path']}，总距离为 {result['distance']}。")
    else:
        steps.append("松弛结束后终点距离仍为 ∞，因此终点不可达。")
    return tool_response(
        result,
        steps,
        "Bellman–Ford 允许负权边；若从起点可达负权回路，则不存在有限的最短路。",
    )


def floyd_warshall_shortest_paths(
    edges: list[Any],
    directed: bool = False,
    vertices: list[Any] | None = None,
    start: Any | None = None,
    end: Any | None = None,
) -> dict[str, Any]:
    required = [value for value in (start, end) if value is not None]
    vertex_values, values_by_key, parsed_edges = _weighted_graph(
        edges, vertices, required, directed, allow_negative=True
    )
    if not vertex_values:
        raise ValueError("vertices or edges must not be empty")
    if (start is None) != (end is None):
        raise ValueError("start and end must be provided together")
    keys = [value_key(value) for value in vertex_values]
    index = {key: position for position, key in enumerate(keys)}
    size = len(keys)
    distances = [[math.inf] * size for _ in range(size)]
    next_vertex: list[list[int | None]] = [[None] * size for _ in range(size)]
    for i in range(size):
        distances[i][i] = 0.0
        next_vertex[i][i] = i
    for source, target, weight in parsed_edges:
        i, j = index[source], index[target]
        if weight < distances[i][j]:
            distances[i][j] = weight
            next_vertex[i][j] = j

    iterations: list[dict[str, Any]] = []
    for middle in range(size):
        updates: list[dict[str, Any]] = []
        for source in range(size):
            for target in range(size):
                candidate = distances[source][middle] + distances[middle][target]
                if candidate < distances[source][target]:
                    old_distance = distances[source][target]
                    distances[source][target] = candidate
                    next_vertex[source][target] = next_vertex[source][middle]
                    updates.append({
                        "source": vertex_values[source],
                        "target": vertex_values[target],
                        "old_distance": _display_distance(old_distance),
                        "new_distance": _display_number(candidate),
                    })
        iterations.append({"via": vertex_values[middle], "updates": updates})

    negative_cycle_vertices = [
        vertex_values[i] for i in range(size) if distances[i][i] < 0
    ]
    path: list[Any] = []
    selected_distance: int | float | None = None
    reachable: bool | None = None
    if start is not None and end is not None:
        source, target = index[value_key(start)], index[value_key(end)]
        reachable = next_vertex[source][target] is not None and not negative_cycle_vertices
        if reachable:
            cursor = source
            path = [vertex_values[cursor]]
            while cursor != target:
                cursor_value = next_vertex[cursor][target]
                if cursor_value is None:
                    path = []
                    reachable = False
                    break
                cursor = cursor_value
                path.append(vertex_values[cursor])
            if reachable:
                selected_distance = _display_number(distances[source][target])

    result = {
        "vertices": vertex_values,
        "distance_matrix": [
            [_display_distance(value) for value in row] for row in distances
        ],
        "has_negative_cycle": bool(negative_cycle_vertices),
        "negative_cycle_vertices": negative_cycle_vertices,
        "iterations": iterations,
        "reachable": reachable,
        "path": path,
        "distance": selected_distance,
    }
    steps = ["建立距离矩阵：主对角线为 0，直接相邻边为边权，其余为 ∞。"]
    for iteration in iterations:
        update_text = "；".join(
            f"d({item['source']},{item['target']})={item['new_distance']}"
            for item in iteration["updates"]
        ) or "无更新"
        steps.append(f"允许 {iteration['via']} 作为中间点：{update_text}。")
    if negative_cycle_vertices:
        steps.append(f"对角线出现负值，负权回路涉及顶点 {negative_cycle_vertices}。")
    elif start is not None:
        steps.append(
            f"由 next 矩阵还原 {start} 到 {end} 的路径 {path}，距离为 {selected_distance}。"
            if reachable
            else f"{start} 到 {end} 不可达。"
        )
    else:
        steps.append("全部中间点处理完成，得到任意两点间的最短距离矩阵。")
    return tool_response(
        result,
        steps,
        "Floyd–Warshall 用动态规划求所有顶点对最短路，并可通过对角线负值检测负权回路。",
    )


def find_euler_trail(
    edges: list[Any],
    directed: bool = False,
    vertices: list[Any] | None = None,
) -> dict[str, Any]:
    vertex_values = stable_unique(vertices or [])
    values_by_key = {value_key(value): value for value in vertex_values}
    parsed: list[tuple[str, str]] = []
    for raw_edge in edges:
        source, target, _ = _parse_edge(raw_edge)
        source_key, target_key = value_key(source), value_key(target)
        if source_key not in values_by_key:
            vertex_values.append(source)
            values_by_key[source_key] = source
        if target_key not in values_by_key:
            vertex_values.append(target)
            values_by_key[target_key] = target
        parsed.append((source_key, target_key))
    if not vertex_values:
        raise ValueError("vertices or edges must not be empty")

    keys = [value_key(value) for value in vertex_values]
    weak_adjacency = {key: set() for key in keys}
    indegree = {key: 0 for key in keys}
    outdegree = {key: 0 for key in keys}
    degree = {key: 0 for key in keys}
    adjacency: dict[str, list[tuple[int, str]]] = {key: [] for key in keys}
    for edge_id, (source, target) in enumerate(parsed):
        weak_adjacency[source].add(target)
        weak_adjacency[target].add(source)
        if directed:
            outdegree[source] += 1
            indegree[target] += 1
            adjacency[source].append((edge_id, target))
        else:
            degree[source] += 1
            degree[target] += 1
            adjacency[source].append((edge_id, target))
            adjacency[target].append((edge_id, source))

    non_isolated = [
        key for key in keys
        if (indegree[key] + outdegree[key] if directed else degree[key]) > 0
    ]
    connected_vertices: set[str] = set()
    if non_isolated:
        queue = deque([non_isolated[0]])
        connected_vertices.add(non_isolated[0])
        while queue:
            current = queue.popleft()
            for neighbor in weak_adjacency[current]:
                if neighbor not in connected_vertices:
                    connected_vertices.add(neighbor)
                    queue.append(neighbor)
    is_connected = all(key in connected_vertices for key in non_isolated)

    start_key = keys[0]
    kind = "none"
    reason = ""
    if not parsed:
        kind = "circuit"
        reason = "图没有边，任选一个顶点即可得到长度为 0 的欧拉回路"
    elif not is_connected:
        reason = "所有非孤立顶点不在同一个弱连通分量中"
    elif directed:
        starts = [key for key in keys if outdegree[key] - indegree[key] == 1]
        ends = [key for key in keys if indegree[key] - outdegree[key] == 1]
        invalid = [key for key in keys if abs(outdegree[key] - indegree[key]) > 1]
        if not starts and not ends and not invalid:
            kind = "circuit"
            start_key = non_isolated[0]
            reason = "每个非孤立顶点的入度等于出度"
        elif len(starts) == 1 and len(ends) == 1 and not invalid:
            kind = "trail"
            start_key = starts[0]
            reason = "恰有一个顶点出度比入度大 1，另一个顶点入度比出度大 1"
        else:
            reason = "有向图的入度与出度差不满足欧拉通路条件"
    else:
        odd = [key for key in keys if degree[key] % 2 == 1]
        if not odd:
            kind = "circuit"
            start_key = non_isolated[0]
            reason = "所有非孤立顶点的度数均为偶数"
        elif len(odd) == 2:
            kind = "trail"
            start_key = odd[0]
            reason = "恰有两个奇度顶点，通路必须从其中一个出发并在另一个结束"
        else:
            reason = f"奇度顶点共有 {len(odd)} 个，不满足 0 个或 2 个的条件"

    path_keys: list[str] = []
    construction_trace: list[dict[str, Any]] = []
    if kind != "none":
        edge_used: set[int] = set()
        positions = {key: 0 for key in keys}
        stack = [start_key]
        reverse_path: list[str] = []
        while stack:
            current = stack[-1]
            options = adjacency[current]
            while positions[current] < len(options) and options[positions[current]][0] in edge_used:
                positions[current] += 1
            if positions[current] < len(options):
                edge_id, neighbor = options[positions[current]]
                positions[current] += 1
                edge_used.add(edge_id)
                stack.append(neighbor)
                construction_trace.append({
                    "action": "use_edge",
                    "edge": [values_by_key[current], values_by_key[neighbor]],
                    "stack": [values_by_key[key] for key in stack],
                })
            else:
                popped = stack.pop()
                reverse_path.append(popped)
                construction_trace.append({
                    "action": "backtrack",
                    "vertex": values_by_key[popped],
                    "partial_path": [values_by_key[key] for key in reversed(reverse_path)],
                })
        path_keys = list(reversed(reverse_path))
        if len(edge_used) != len(parsed):
            kind = "none"
            reason = "构造未能覆盖全部边"
            path_keys = []

    degree_details = [
        {
            "vertex": values_by_key[key],
            **(
                {"indegree": indegree[key], "outdegree": outdegree[key]}
                if directed
                else {"degree": degree[key]}
            ),
        }
        for key in keys
    ]
    result = {
        "kind": kind,
        "is_eulerian": kind != "none",
        "has_euler_circuit": kind == "circuit",
        "has_euler_trail": kind in {"trail", "circuit"},
        "directed": directed,
        "connected": is_connected or not non_isolated,
        "degree_details": degree_details,
        "path": [values_by_key[key] for key in path_keys],
        "reason": reason,
        "construction_trace": construction_trace,
    }
    degree_text = "，".join(
        (
            f"{item['vertex']}(入={item['indegree']},出={item['outdegree']})"
            if directed
            else f"{item['vertex']}({item['degree']})"
        )
        for item in degree_details
    )
    steps = [
        f"统计{'入度与出度' if directed else '各顶点度数'}：{degree_text}。",
        "忽略孤立顶点后检查连通性：" + ("通过。" if is_connected or not non_isolated else "不通过。"),
        f"按欧拉图判定条件得到：{reason}。",
    ]
    if kind != "none":
        steps.append(
            f"使用 Hierholzer 算法逐边入栈、无边可走时回退，得到 {path_keys and [values_by_key[key] for key in path_keys]}。"
        )
    return tool_response(
        result,
        steps,
        "欧拉通路恰好经过每条边一次；欧拉回路还要求起点与终点相同。",
    )


def check_bipartite(matrix: list[list[int | bool]]) -> dict[str, Any]:
    if not matrix:
        raise ValueError("matrix must not be empty")
    size = len(matrix)
    if any(len(row) != size for row in matrix):
        raise ValueError("adjacency matrix must be square")
    if any(value not in (0, 1, False, True) for row in matrix for value in row):
        raise ValueError("adjacency matrix values must be 0/1 or true/false")

    adjacency = [set() for _ in range(size)]
    for i in range(size):
        for j in range(size):
            if matrix[i][j] or matrix[j][i]:
                adjacency[i].add(j)
                adjacency[j].add(i)

    colors: list[int | None] = [None] * size
    conflict: list[int] | None = None
    traversal: list[int] = []
    for source in range(size):
        if colors[source] is not None:
            continue
        colors[source] = 0
        queue = deque([source])
        while queue and conflict is None:
            current = queue.popleft()
            traversal.append(current)
            for neighbor in sorted(adjacency[current]):
                if colors[neighbor] is None:
                    colors[neighbor] = 1 - int(colors[current])
                    queue.append(neighbor)
                elif colors[neighbor] == colors[current]:
                    conflict = [current, neighbor]
                    break

    is_bipartite = conflict is None
    result = {
        "is_bipartite": is_bipartite,
        "partitions": {
            "left": [index for index, color in enumerate(colors) if color == 0],
            "right": [index for index, color in enumerate(colors) if color == 1],
        } if is_bipartite else None,
        "colors": colors,
        "conflict_edge": conflict,
    }
    steps = [
        "把邻接矩阵转换为无向邻接表。",
        "对每个连通分量执行广度优先搜索并交替染成 0、1 两色。",
        f"访问顶点顺序为 {traversal}。",
        "所有相邻顶点颜色均不同。" if is_bipartite else f"边 {conflict} 的两个端点颜色相同，产生冲突。",
    ]
    return tool_response(result, steps, "图可二分当且仅当它可以被二染色；非对称矩阵按无向图处理。")
