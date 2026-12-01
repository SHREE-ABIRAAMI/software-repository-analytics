"""Hybrid static code analyzer (Radon + Python AST with Tree-sitter fallback)."""

import ast
import warnings
from collections import Counter
from dataclasses import dataclass, field

import tree_sitter_python as tspython
from radon.complexity import cc_visit
from radon.metrics import mi_visit
from radon.raw import analyze as radon_raw
from tree_sitter import Language, Parser

_TS_LANGUAGE = Language(tspython.language())
_NESTING_AST_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
)
_TS_NESTING_TYPES = {
    "if_statement",
    "for_statement",
    "while_statement",
    "try_statement",
    "with_statement",
}


@dataclass
class StaticAnalysisResult:
    """Normalized structural and complexity metrics for one Python source file."""

    analysis_tool: str
    parse_status: str
    loc: int
    sloc: int
    comments: int
    cyclomatic_complexity_avg: float
    cyclomatic_complexity_max: float
    cyclomatic_complexity_total: float
    maintainability_index: float | None
    function_count: int
    class_count: int
    max_function_loc: int
    avg_function_loc: float
    max_class_loc: int
    max_nesting_depth: int
    import_count: int
    internal_import_count: int
    duplication_indicator: float
    metrics_detail: dict = field(default_factory=dict)


def _compute_ast_nesting(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        next_depth = depth + 1 if isinstance(child, _NESTING_AST_NODES) else depth
        best = max(best, _compute_ast_nesting(child, next_depth))
    return best


def _compute_duplication_indicator(code: str) -> float:
    """Return ratio of repeated non-trivial lines (>=25 chars) within the file."""
    lines = [
        ln.strip()
        for ln in code.splitlines()
        if len(ln.strip()) >= 25 and not ln.strip().startswith("#")
    ]
    if len(lines) < 4:
        return 0.0
    counts = Counter(lines)
    repeated = sum(cnt - 1 for cnt in counts.values() if cnt > 1)
    return round(repeated / len(lines), 4)


def _node_loc(node: ast.AST) -> int:
    start = getattr(node, "lineno", 0) or 0
    end = getattr(node, "end_lineno", start) or start
    return max(end - start + 1, 1)


def _analyze_with_tree_sitter(code: str, error_msg: str) -> StaticAnalysisResult:
    parser = Parser(_TS_LANGUAGE)
    tree = parser.parse(code.encode("utf-8", errors="replace"))

    fn_locs: list[int] = []
    cls_locs: list[int] = []
    imports = 0
    max_depth = 0

    stack: list[tuple[object, int]] = [(tree.root_node, 0)]
    while stack:
        node, depth = stack.pop()
        ntype = node.type  # type: ignore[attr-defined]
        max_depth = max(max_depth, depth)
        if ntype == "function_definition":
            span = node.end_point[0] - node.start_point[0] + 1  # type: ignore[attr-defined]
            fn_locs.append(max(span, 1))
        elif ntype == "class_definition":
            span = node.end_point[0] - node.start_point[0] + 1  # type: ignore[attr-defined]
            cls_locs.append(max(span, 1))
        elif ntype in ("import_statement", "import_from_statement"):
            imports += 1

        next_depth = depth + 1 if ntype in _TS_NESTING_TYPES else depth
        for child in node.children:  # type: ignore[attr-defined]
            stack.append((child, next_depth))

    lines = code.splitlines()
    sloc = sum(1 for ln in lines if ln.strip() and not ln.strip().startswith("#"))
    comments = sum(1 for ln in lines if ln.strip().startswith("#"))
    return StaticAnalysisResult(
        analysis_tool="tree_sitter_fallback",
        parse_status="fallback",
        loc=len(lines),
        sloc=sloc,
        comments=comments,
        cyclomatic_complexity_avg=0.0,
        cyclomatic_complexity_max=0.0,
        cyclomatic_complexity_total=0.0,
        maintainability_index=None,
        function_count=len(fn_locs),
        class_count=len(cls_locs),
        max_function_loc=max(fn_locs, default=0),
        avg_function_loc=round(sum(fn_locs) / len(fn_locs), 2) if fn_locs else 0.0,
        max_class_loc=max(cls_locs, default=0),
        max_nesting_depth=max_depth,
        import_count=imports,
        internal_import_count=0,
        duplication_indicator=_compute_duplication_indicator(code),
        metrics_detail={"fallback_reason": error_msg, "has_ts_errors": tree.root_node.has_error},
    )


def analyze_python_source(
    code: str, internal_roots: set[str] | None = None
) -> StaticAnalysisResult:
    """Analyze Python source code with Radon + Python AST, falling back to Tree-sitter."""
    roots = {r.lower() for r in (internal_roots or set())}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            tree = ast.parse(code)
            raw = radon_raw(code)
            blocks = cc_visit(code)
            mi = mi_visit(code, multi=True)
        except SyntaxError as exc:
            return _analyze_with_tree_sitter(code, f"SyntaxError line {exc.lineno}: {exc.msg}")
        except (ValueError, RuntimeError, TypeError) as exc:
            return _analyze_with_tree_sitter(code, f"Analyzer fallback: {exc}")

    fn_locs: list[int] = []
    cls_locs: list[int] = []
    import_count = 0
    internal_imports = 0

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn_locs.append(_node_loc(node))
        elif isinstance(node, ast.ClassDef):
            cls_locs.append(_node_loc(node))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                import_count += 1
                top = alias.name.split(".", 1)[0].lower()
                if top in roots:
                    internal_imports += 1
        elif isinstance(node, ast.ImportFrom):
            import_count += 1
            if node.level > 0 or node.module and node.module.split(".", 1)[0].lower() in roots:
                internal_imports += 1

    cc_values = [float(b.complexity) for b in blocks]
    cc_total = round(sum(cc_values), 2)
    cc_avg = round(cc_total / len(cc_values), 2) if cc_values else 0.0
    cc_max = round(max(cc_values, default=0.0), 2)

    return StaticAnalysisResult(
        analysis_tool="radon+ast",
        parse_status="ok",
        loc=int(raw.loc),
        sloc=int(raw.sloc),
        comments=int(raw.comments),
        cyclomatic_complexity_avg=cc_avg,
        cyclomatic_complexity_max=cc_max,
        cyclomatic_complexity_total=cc_total,
        maintainability_index=round(float(mi), 2),
        function_count=len(fn_locs),
        class_count=len(cls_locs),
        max_function_loc=max(fn_locs, default=0),
        avg_function_loc=round(sum(fn_locs) / len(fn_locs), 2) if fn_locs else 0.0,
        max_class_loc=max(cls_locs, default=0),
        max_nesting_depth=_compute_ast_nesting(tree),
        import_count=import_count,
        internal_import_count=internal_imports,
        duplication_indicator=_compute_duplication_indicator(code),
        metrics_detail={
            "lloc": int(raw.lloc),
            "blank": int(raw.blank),
            "multi": int(raw.multi),
            "cc_block_count": len(cc_values),
        },
    )
