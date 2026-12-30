"""Pure planning functions. Historical timings never establish test success."""

import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path, PurePosixPath

LEGACY_JUNIT_PREFIX = "apps.erp-server."


def _file(value):
    path = value.replace("\\", "/")
    parts = PurePosixPath(path).parts
    if (
        not parts
        or PurePosixPath(path).as_posix() != path
        or any(part in {".", ".."} or ":" in part for part in parts)
        or path.startswith(("/", "-"))
        or not path.endswith(".py")
        or any(ord(char) < 32 for char in path)
    ):
        raise ValueError(f"Unsafe or invalid test file: {value!r}")
    return path


def _nodes(values):
    if not isinstance(values, list) or not values:
        raise ValueError("Collection must contain at least one node ID")
    result = []
    spellings = {}
    for value in values:
        if not isinstance(value, str) or "::" not in value:
            raise ValueError("Invalid collection node ID")
        raw, suffix = value.split("::", 1)
        path = _file(raw)
        if not suffix or any(ord(char) < 32 for char in suffix):
            raise ValueError("Invalid collection test name")
        if path in spellings and spellings[path] != raw:
            raise ValueError(f"Duplicate file spelling: {path}")
        spellings[path] = raw
        result.append(f"{path}::{suffix}")
    if len(result) != len(set(result)):
        raise ValueError("Duplicate collected node ID")
    return sorted(result)


def parse_collection(output):
    """Parse controlled pytest -o addopts= --collect-only -q output, fail closed."""
    nodes = []
    count = None
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        summary = re.fullmatch(r"(\d+) tests? collected in [\d.]+s", line)
        if summary and count is None:
            count = int(summary[1])
        elif count is None and "::" in line:
            nodes.append(line)
        else:
            raise ValueError(f"Unrecognized collection output: {line[:160]!r}")
    if count is None or count != len(nodes):
        raise ValueError("Missing or mismatched pytest collection count")
    return _nodes(nodes)


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def _seconds(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid duration: {value!r}") from exc
    if isinstance(value, bool) or not math.isfinite(number) or number < 0:
        raise ValueError(f"Non-finite or negative duration: {value!r}")
    return number


def _case_node(case, files):
    # Reports predating the explicit backend pytest root include the repository prefix.
    classname = case.get("classname", "").removeprefix(LEGACY_JUNIT_PREFIX)
    name = case.get("name", "")
    if not name:
        raise ValueError("JUnit testcase has no name")
    matches = [
        path
        for path in files
        if classname == path[:-3].replace("/", ".")
        or classname.startswith(path[:-3].replace("/", ".") + ".")
    ]
    class_file = max(matches, key=len) if matches else None
    raw_file = case.get("file", "").replace("\\", "/")
    file_matches = [path for path in files if raw_file == path or raw_file.endswith("/" + path)]
    if len(file_matches) > 1:
        raise ValueError(f"Ambiguous JUnit file: {raw_file}")
    file_attr = file_matches[0] if file_matches else None
    if raw_file and file_attr is None:
        return f"{raw_file}::{name}"
    if file_attr and class_file and file_attr != class_file:
        raise ValueError(f"Conflicting JUnit classname and file: {raw_file}")
    path = file_attr or class_file
    if path is None:
        return f"{classname}::{name}"
    class_suffix = classname[len(path[:-3].replace("/", ".")) :].lstrip(".") if class_file else ""
    depth = 0
    class_parts = []
    for character in class_suffix:
        if character == "[":
            depth += 1
        elif character == "]":
            depth = max(0, depth - 1)
        class_parts.append("::" if character == "." and depth == 0 else character)
    return "::".join(part for part in (path, "".join(class_parts), name) if part)


def read_history(report_paths, nodeids):
    """Accept explicit disjoint final reports; duplicate sources/cases are errors."""
    nodes = set(_nodes(nodeids))
    files = {node.split("::", 1)[0] for node in nodes}
    reports, durations, unknown = [], {}, []
    seen_paths, seen_hashes, seen_cases = set(), set(), set()
    for report_path in report_paths:
        path = Path(report_path).resolve()
        data = path.read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        if path in seen_paths or checksum in seen_hashes:
            raise ValueError(f"Duplicate JUnit report: {path}")
        seen_paths.add(path)
        seen_hashes.add(checksum)
        try:
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            raise ValueError(f"Bad JUnit XML: {path}") from exc
        if root.tag not in {"testsuite", "testsuites"}:
            raise ValueError(f"Not a JUnit testsuite: {path}")
        cases = list(root.iter("testcase"))
        if not cases:
            raise ValueError(f"Empty JUnit report: {path}")
        for case in cases:
            duration = _seconds(case.get("time"))
            node = _case_node(case, files)
            if node in seen_cases:
                raise ValueError(
                    f"Overlapping JUnit testcase; select final disjoint reports: {node}"
                )
            seen_cases.add(node)
            if node in nodes:
                durations[node] = duration
            else:
                unknown.append(node)
        reports.append({"path": path.as_posix(), "sha256": checksum})
    return {
        "durations": durations,
        "reports": sorted(reports, key=lambda item: item["path"]),
        "unknown_history": sorted(unknown),
    }


def _partition(weights, shard_count):
    groups = [{"files": [], "seconds": 0.0} for _ in range(shard_count)]
    for path in sorted(weights, key=lambda item: (-weights[item], item)):
        index = min(
            range(shard_count),
            key=lambda item: (
                groups[item]["seconds"],
                bool(groups[item]["files"]),
                item,
            ),
        )
        groups[index]["files"].append(path)
        groups[index]["seconds"] += weights[path]
    return groups


def simulate_makespan(group_seconds, concurrency):
    """Simulate a fixed group-index queue on N workers; perform no execution."""
    if type(concurrency) is not int or not 1 <= concurrency <= len(group_seconds):
        raise ValueError("Concurrency must be between 1 and the shard count")
    workers = [0.0] * concurrency
    for duration in group_seconds:
        worker = min(range(concurrency), key=lambda index: (workers[index], index))
        workers[worker] = _seconds(workers[worker] + _seconds(duration))
    return max(workers)


def make_plan(head, nodeids, history, shard_count, concurrency=None):
    """LPT distributes entire files; missing timings get max(1s, slowest known test)."""
    if not isinstance(head, str) or re.fullmatch(r"[0-9a-f]{40}", head) is None:
        raise ValueError("HEAD must be a full 40-character Git SHA")
    nodes = _nodes(nodeids)
    counts = Counter(node.split("::", 1)[0] for node in nodes)
    if type(shard_count) is not int or not 1 <= shard_count <= len(counts):
        raise ValueError("Shard count must be between 1 and the collected file count")
    if concurrency is None:
        concurrency = shard_count
    known = history["durations"]
    if not set(known).issubset(nodes):
        raise ValueError("History contains non-collected duration keys")
    fallback = max([1.0, *(_seconds(value) for value in known.values())])
    estimates = dict.fromkeys(sorted(counts), 0.0)
    for node in nodes:
        estimates[node.split("::", 1)[0]] += _seconds(known.get(node, fallback))
    if any(not math.isfinite(value) for value in estimates.values()):
        raise ValueError("Estimated duration overflow")
    shards = _partition(estimates, shard_count)
    legacy = _partition(
        {
            path: count + (400 if "migration" in PurePosixPath(path).name else 0)
            for path, count in counts.items()
        },
        shard_count,
    )
    legacy_seconds = [sum(estimates[path] for path in group["files"]) for group in legacy]
    return {
        "schema_version": 1,
        "head": head,
        "collection": nodes,
        "collection_sha256": _digest(nodes),
        "reports": history["reports"],
        "coverage": {
            "known_tests": len(known),
            "total_tests": len(nodes),
            "known_files": len({node.split("::", 1)[0] for node in known}),
            "total_files": len(counts),
        },
        "missing_nodeids": sorted(set(nodes) - set(known)),
        "unknown_history": history["unknown_history"],
        "fallback_seconds_per_test": fallback,
        "estimates": [{"file": path, "seconds": value} for path, value in estimates.items()],
        "shards": shards,
        "comparison": {
            "estimate_only": True,
            "concurrency": concurrency,
            "lpt_makespan_seconds": simulate_makespan([g["seconds"] for g in shards], concurrency),
            "legacy_makespan_seconds": simulate_makespan(legacy_seconds, concurrency),
            "legacy_shards": [group["files"] for group in legacy],
        },
    }


def _shape(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys.split()):
        raise ValueError("Plan has missing or non-whitelisted fields")


def check_plan(plan, head, nodeids):
    """Validate the data-only schema, closed partition, fixed HEAD and exact node set."""
    _shape(
        plan,
        "schema_version head collection collection_sha256 reports coverage missing_nodeids "
        "unknown_history fallback_seconds_per_test estimates shards comparison",
    )
    if type(plan["schema_version"]) is not int or plan["schema_version"] != 1:
        raise ValueError("Unsupported plan schema")
    if plan["head"] != head or not re.fullmatch(r"[0-9a-f]{40}", str(head)):
        raise ValueError("HEAD changed; regenerate explicitly at the desired commit")
    nodes = _nodes(nodeids)
    if plan["collection"] != nodes or plan["collection_sha256"] != _digest(nodes):
        raise ValueError("Collection changed; regenerate the plan")
    files = {node.split("::", 1)[0] for node in nodes}
    if not isinstance(plan["shards"], list) or not 1 <= len(plan["shards"]) <= len(files):
        raise ValueError("Invalid shard count")
    assigned = []
    for group in plan["shards"]:
        _shape(group, "files seconds")
        _seconds(group["seconds"])
        if not isinstance(group["files"], list) or not group["files"]:
            raise ValueError("Empty or invalid shard")
        if any(not isinstance(path, str) or path not in files for path in group["files"]):
            raise ValueError("Shard contains a non-collected file")
        assigned.extend(group["files"])
    if len(assigned) != len(files) or set(assigned) != files:
        raise ValueError("Shards must contain every collected file exactly once")
    estimates = {}
    for estimate in plan["estimates"]:
        _shape(estimate, "file seconds")
        path = estimate["file"]
        if not isinstance(path, str) or path not in files or path in estimates:
            raise ValueError("Invalid or duplicate estimated file")
        estimates[path] = _seconds(estimate["seconds"])
    if set(estimates) != files or plan["shards"] != _partition(estimates, len(plan["shards"])):
        raise ValueError("Inconsistent estimates or partition")
    if not isinstance(plan["reports"], list):
        raise ValueError("Invalid report list")
    for report in plan["reports"]:
        _shape(report, "path sha256")
        if not isinstance(report["path"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", str(report["sha256"])
        ):
            raise ValueError("Invalid report provenance")
    _shape(plan["coverage"], "known_tests total_tests known_files total_files")
    coverage = plan["coverage"]
    if any(type(value) is not int or value < 0 for value in coverage.values()):
        raise ValueError("Invalid coverage")
    missing = plan["missing_nodeids"]
    if (
        not isinstance(missing, list)
        or any(not isinstance(node, str) for node in missing)
        or missing != sorted(set(missing))
        or not set(missing).issubset(nodes)
    ):
        raise ValueError("Invalid missing timing list")
    known_nodes = set(nodes) - set(missing)
    if coverage != {
        "known_tests": len(known_nodes),
        "total_tests": len(nodes),
        "known_files": len({n.split("::", 1)[0] for n in known_nodes}),
        "total_files": len(files),
    }:
        raise ValueError("Coverage disagrees with collection")
    if not isinstance(plan["unknown_history"], list) or any(
        not isinstance(node, str) for node in plan["unknown_history"]
    ):
        raise ValueError("Invalid unknown history list")
    if _seconds(plan["fallback_seconds_per_test"]) < 1:
        raise ValueError("Invalid fallback estimate")
    _shape(
        plan["comparison"],
        "estimate_only concurrency lpt_makespan_seconds legacy_makespan_seconds legacy_shards",
    )
    counts = Counter(node.split("::", 1)[0] for node in nodes)
    legacy = _partition(
        {
            path: count + (400 if "migration" in PurePosixPath(path).name else 0)
            for path, count in counts.items()
        },
        len(plan["shards"]),
    )
    expected = {
        "estimate_only": True,
        "concurrency": plan["comparison"]["concurrency"],
        "lpt_makespan_seconds": simulate_makespan(
            [g["seconds"] for g in plan["shards"]], plan["comparison"]["concurrency"]
        ),
        "legacy_makespan_seconds": simulate_makespan(
            [sum(estimates[path] for path in group["files"]) for group in legacy],
            plan["comparison"]["concurrency"],
        ),
        "legacy_shards": [group["files"] for group in legacy],
    }
    if plan["comparison"] != expected:
        raise ValueError("Invalid estimate-only comparison")
    return [group["files"][:] for group in plan["shards"]]
