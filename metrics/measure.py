#!/usr/bin/env python3
"""Mede Ca, Ce, I, A e D nos módulos Python de um checkout do helpdesk."""
import argparse
import ast
import csv
from dataclasses import dataclass
from html import escape
from pathlib import Path


@dataclass(frozen=True)
class Measurement:
    component: str
    ca: int
    ce: int
    i: float
    a: float
    d: float


def module_files(root: Path) -> dict[str, Path]:
    return {
        ".".join(path.relative_to(root).with_suffix("").parts): path
        for path in sorted(root.rglob("*.py"))
        if path.name != "__init__.py" and "__pycache__" not in path.parts
    }


def internal_name(qualified: str, package_name: str) -> str | None:
    if qualified == package_name:
        return ""
    prefix = package_name + "."
    return qualified[len(prefix):] if qualified.startswith(prefix) else None


def dependencies(name: str, tree: ast.AST, components: set[str], package_name: str) -> set[str]:
    package = [package_name, *name.split(".")[:-1]]
    result = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            candidates = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level > len(package):
                    continue
                parent = ".".join(package[:len(package) - node.level + 1])
                origin = ".".join(filter(None, (parent, node.module)))
            else:
                origin = node.module or ""
            candidates = [origin, *(origin + "." + alias.name for alias in node.names if alias.name != "*")]
        else:
            continue
        for candidate in candidates:
            target = internal_name(candidate, package_name)
            if target in components and target != name:
                result.add(target)
    return result


def abstraction(tree: ast.AST) -> float:
    kinds = {"abc.ABC", "typing.Protocol"}
    aliases = {}
    classes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(alias.name in {"abc", "typing"} for alias in node.names):
            for alias in node.names:
                if alias.name in {"abc", "typing"}:
                    aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in {"abc", "typing"}:
            for alias in node.names:
                qualified = node.module + "." + alias.name
                if qualified in kinds:
                    aliases[alias.asname or alias.name] = qualified
        elif isinstance(node, ast.ClassDef):
            classes.append(node)

    def canonical(expr: ast.expr) -> str:
        if isinstance(expr, ast.Subscript):
            return canonical(expr.value)
        if isinstance(expr, ast.Name):
            return aliases.get(expr.id, expr.id)
        if isinstance(expr, ast.Attribute):
            return canonical(expr.value) + "." + expr.attr
        return ""

    return sum(any(canonical(base) in kinds for base in cls.bases) for cls in classes) / len(classes) if classes else 0.0


def measure(root: Path) -> list[Measurement]:
    files = module_files(root)
    if not files:
        raise ValueError(f"nenhum módulo .py em {root}")
    trees = {name: ast.parse(path.read_bytes(), filename=str(path)) for name, path in files.items()}
    edges = {name: dependencies(name, tree, set(files), root.name) for name, tree in trees.items()}
    rows = []
    for name, tree in sorted(trees.items()):
        ca = sum(name in targets for targets in edges.values())
        ce = len(edges[name])
        instability = ce / (ca + ce) if ca + ce else 0.0
        abstractness = abstraction(tree)
        rows.append(Measurement(name, ca, ce, instability, abstractness,
                                abs(abstractness + instability - 1)))
    return rows


def write_csv(rows: list[Measurement], output: Path) -> None:
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("component", "ca", "ce", "i", "a", "d"))
        for row in rows:
            writer.writerow((row.component, row.ca, row.ce,
                             f"{row.i:.2f}", f"{row.a:.2f}", f"{row.d:.2f}"))


def write_svg(rows: list[Measurement], output: Path, label: str) -> None:
    graph_x, graph_y, size = 70, 65, 360
    height = max(500, 106 + 23 * len(rows))
    width = max(740, 520 + max(len(row.component) for row in rows) * 8)
    title = escape(label)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Abstração por instabilidade: {title}" viewBox="0 0 {width} {height}">',
        '<style>text{font-family:system-ui,sans-serif;fill:#1e293b;font-size:12px}.title{font-size:19px;font-weight:700}.axis{font-size:14px;font-weight:700}.grid{stroke:#dbe4ed}</style>',
        f'<rect width="{width}" height="{height}" fill="#fff"/>',
        f'<text class="title" x="70" y="34">Main Sequence · {title}</text>',
    ]

    def x(i: float) -> float:
        return graph_x + i * size

    def y(a: float) -> float:
        return graph_y + (1 - a) * size

    parts.append(f'<path d="M{x(0)} {y(0)} L{x(.5)} {y(0)} L{x(0)} {y(.5)} Z" fill="#fff0e9"/>')
    for step in range(6):
        tick = step / 5
        parts.extend((
            f'<path class="grid" d="M{x(tick)} {y(0)} L{x(tick)} {y(1)} M{x(0)} {y(tick)} L{x(1)} {y(tick)}"/>',
            f'<text text-anchor="middle" x="{x(tick)}" y="{y(0)+20}">{tick:.1f}</text>',
            f'<text text-anchor="end" x="{x(0)-9}" y="{y(tick)+4}">{tick:.1f}</text>',
        ))
    parts.extend((
        f'<path d="M{x(0)} {y(1)} V{y(0)} H{x(1)}" stroke="#334155" fill="none"/>',
        f'<path d="M{x(0)} {y(1)} L{x(1)} {y(0)}" stroke="#64748b" stroke-width="2" stroke-dasharray="6 4"/>',
        f'<text class="axis" text-anchor="middle" x="{x(.5)}" y="{y(0)+49}">I · Instabilidade</text>',
        '<text class="axis" text-anchor="middle" transform="translate(21 245) rotate(-90)">A · Abstração</text>',
        '<text class="axis" x="480" y="76">Componentes</text>',
    ))
    grouped = {}
    for number, row in enumerate(rows, 1):
        grouped.setdefault((row.i, row.a), []).append(number)
        parts.append(f'<text x="480" y="{76+23*number}">{number}. {escape(row.component)}</text>')
    for (i, a), numbers in grouped.items():
        tag = ", ".join(map(str, numbers))
        label_y = y(a) + 19 if a > .9 else y(a) - 8
        parts.append(f'<circle cx="{x(i)}" cy="{y(a)}" r="5" fill="#125ca5"><title>{tag} · I={i:.2f}, A={a:.2f}</title></circle>')
        parts.append(f'<text x="{x(i)+8}" y="{label_y}">{tag}</text>')
    output.write_text("\n".join([*parts, "</svg>", ""]), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", type=Path, help="caminho de app/helpdesk no checkout medido")
    parser.add_argument("name", help="nome da medição (ex.: v1-coupled)")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "results")
    args = parser.parse_args()
    if not args.code.is_dir():
        parser.error(f"diretório inexistente: {args.code}")
    if not args.name or any(not (c.isascii() and (c.isalnum() or c in "._-")) for c in args.name) or args.name in {".", ".."}:
        parser.error("use apenas letras ASCII, dígitos, ponto, hífen ou sublinhado no nome")
    try:
        rows = measure(args.code.resolve())
    except (OSError, SyntaxError, ValueError) as exc:
        parser.error(str(exc))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(rows, args.output_dir / f"{args.name}.csv")
    write_svg(rows, args.output_dir / f"{args.name}.svg", args.name)


if __name__ == "__main__":
    main()

