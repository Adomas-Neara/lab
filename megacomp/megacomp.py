"""Field-by-field diff of two report CSVs.

Usage:
	python megacomp.py a.csv b.csv [--key ID] [--out diff.csv] [--ignore FIELD ...]
	python megacomp_gui.py   (browser UI: inputs_csv/ -> outputs_csv/ + outputs_txt/)

Rows are matched by --key (default ID), falling back to row order if the key is missing.
Fields present in only one CSV, or whose detected type (boolean, int, real, string) differs
between A and B, are reported and dropped. Each remaining field gets a status per row:
	boolean      unchanged | true -> false | false -> true
	int / real   = | < | >   (A vs B, reals equal within EPSILON); summary lists the top 10 lowest and highest B - A per field
	string       = | !=
	any          null_mismatch when only one side is empty
Fields passed to --ignore are still compared but left out of the overview tables.
Writes the diff CSV (default <a>_vs_<b>.csv) plus a .txt copy of the printed summary.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd


EPSILON = 0.01
BOOLS = {"true": True, "false": False}
UNCHANGED = {"", "=", "unchanged"}
TOP_ROWS = 10
HISTOGRAM_EDGES = 6
CHUNK_ROWS = 50_000

ID_FIELD_NAME = "ID"

Progress = Callable[[float, str], None]


def field_type(values: pd.Series) -> str | None:
	values = values.dropna()
	if values.empty:
		return None
	if values.str.lower().isin(BOOLS.keys()).all():
		return "boolean"
	numbers = pd.to_numeric(values, errors="coerce")
	if numbers.isna().any():
		return "string"
	return "real" if values.str.contains(r"[.eE]").any() else "int"


def parse(values: pd.Series, kind: str) -> pd.Series:
	if kind == "boolean":
		return values.str.lower().map(BOOLS)
	if kind in ("int", "real"):
		return pd.to_numeric(values, errors="coerce")
	return values


def compare(a: pd.Series, b: pd.Series, kind: str) -> pd.Series:
	status = pd.Series("", index=a.index, dtype=object)
	if kind == "boolean":
		status[a.eq(b)] = "unchanged"
		status[a.eq(True) & b.eq(False)] = "true -> false"
		status[a.eq(False) & b.eq(True)] = "false -> true"
	elif kind in ("int", "real"):
		tolerance = EPSILON if kind == "real" else 0
		status[(a - b).abs().le(tolerance)] = "="
		status[(b - a).gt(tolerance)] = "<"
		status[(a - b).gt(tolerance)] = ">"
	else:
		status[a.eq(b)] = "="
		status[a.notna() & b.notna() & a.ne(b)] = "!="
	status[a.isna() != b.isna()] = "null_mismatch"
	return status


def table(headers: list[str], rows: list[list]) -> list[str]:
	cells = [[str(c) for c in headers]] + [[f"{c:,}" if isinstance(c, int) else str(c) for c in row] for row in rows]
	widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
	numeric = [all(row[i].replace(",", "").replace(".", "").rstrip("%").lstrip("+-").isdigit() for row in cells[1:]) for i in range(len(headers))]
	line = lambda row: "  | " + " | ".join(c.rjust(w) if n else c.ljust(w) for c, w, n in zip(row, widths, numeric)) + " |"
	rule = "  +" + "+".join("-" * (w + 2) for w in widths) + "+"
	return [rule, line(cells[0]), rule] + [line(row) for row in cells[1:]] + [rule]


def percent(fraction: float, sign: str = "") -> str:
	return f"{np.trunc(round(fraction * 10_000, 6)) / 100:{sign},.2f}%"


def overview(output: pd.DataFrame, kinds: dict[str, str], key: str | None) -> list[dict]:
	changed = ~output.isin(UNCHANGED)
	per_row = changed.sum(axis=1)
	per_field = changed.sum().sort_values(ascending=False)
	total = len(output)
	pct = lambda n: percent(n / total) if total else "-"
	changed_rows = int(per_row.gt(0).sum())

	tables = [{"title": "Overview", "headers": ["Metric", "Value"], "rows": [
		["Rows compared", total],
		["Rows with any change", f"{changed_rows:,} ({pct(changed_rows)})"],
		["Rows fully unchanged", f"{total - changed_rows:,} ({pct(total - changed_rows)})"],
		["Fields compared", len(output.columns)],
		["Fields with changes", int(per_field.gt(0).sum())],
		["Fields never changed", int(per_field.eq(0).sum())],
		["Total changed cells", int(per_field.sum())],
		["Avg changed fields per changed row", f"{per_row[per_row.gt(0)].mean():.2f}" if changed_rows else "-"],
		["Most changed field", f"{per_field.index[0]} ({int(per_field.iloc[0]):,})" if per_field.gt(0).any() else "-"],
		["Most changed row", f"{per_row.idxmax()} ({int(per_row.max())} fields)" if changed_rows else "-"],
	]}]

	nulls = output.eq("null_mismatch").sum()
	tables.append({"title": "Changes per field", "headers": ["Field", "Type", "Changed", "% rows", "Null mismatch", "Value changes"], "rows": [
		[field, kinds[field], int(n), pct(n), int(nulls[field]), int(n - nulls[field])] for field, n in per_field.items() if n
	]})

	distribution = per_row.value_counts().sort_index()
	tables.append({"title": "Changed fields per row", "headers": ["# fields changed", "Rows", "% rows"], "rows": [
		[int(k), int(v), pct(v)] for k, v in distribution.items()
	]})

	top = per_row[per_row.gt(0)].sort_values(ascending=False, kind="stable").head(TOP_ROWS)
	if not top.empty:
		tables.append({"title": f"Top {len(top)} most changed rows", "headers": [key or "row", "# changed", "Fields"], "rows": [
			[str(idx), int(n), ", ".join(changed.columns[changed.loc[idx]])] for idx, n in top.items()
		]})
	return tables


def histogram(delta: pd.Series) -> list[list]:
	magnitude = delta.abs()
	low, high = magnitude.min(), magnitude.max()
	nice = [m * 10.0 ** k for k in range(int(np.floor(np.log10(low))), int(np.ceil(np.log10(high))) + 1) for m in (1, 2, 5)]
	edges = [e for e in nice if low < e < high]
	while len(edges) > HISTOGRAM_EDGES:
		edges = edges[1::2]
	bounds = [0.0] + edges + [np.inf]
	num = lambda v, sign: f"{sign}{v:,.6g}" if v else "0"
	count = lambda side: pd.cut(magnitude[side], bounds, labels=False).value_counts().reindex(range(len(bounds) - 1), fill_value=0).tolist()
	tail = lambda lo, sign: f"{'>' if sign == '+' else '<'} {num(lo, sign)}" if lo else f"any {sign}"
	down = [[f"{num(hi, '-')} to {num(lo, '-')}" if hi < np.inf else tail(lo, "-"), int(n), -1] for lo, hi, n in zip(bounds, bounds[1:], count(delta.lt(0)))]
	up = [[f"{num(lo, '+')} to {num(hi, '+')}" if hi < np.inf else tail(lo, "+"), int(n), 1] for lo, hi, n in zip(bounds, bounds[1:], count(delta.gt(0)))]
	return down[::-1] + up


def top_diffs(numbers: dict[str, tuple[str, pd.Series, pd.Series]], key: str | None) -> list[dict]:
	tables = []
	for field, (kind, a, b) in numbers.items():
		delta = (b - a).dropna()
		delta = delta[delta.abs().gt(EPSILON if kind == "real" else 0)]
		if delta.empty:
			continue
		decimals = 0 if kind == "int" else 3
		num = lambda v: f"{v:,.{decimals}f}"
		pct = lambda d, base: percent(d / abs(base), "+") if base else "-"
		lower = delta[delta.lt(0)].sort_values(kind="stable").head(TOP_ROWS).index
		higher = delta[delta.gt(0)].sort_values(ascending=False, kind="stable").head(TOP_ROWS).index
		top = lower.append(higher)
		tables.append({"title": f"Top {len(lower)} lower / {len(higher)} higher diffs: {field} (B - A)", "headers": [key or "row", "A", "B", "Diff", "% change"], "rows": [
			[str(idx), num(a[idx]), num(b[idx]), f"{delta[idx]:+,.{decimals}f}", pct(delta[idx], a[idx])] for idx in top
		], "histogram": histogram(delta)})
	return tables


def load(path: Path, key: str | None, progress: Callable[[float], None] = lambda fraction: None) -> pd.DataFrame:
	size = path.stat().st_size or 1
	chunks = []
	with open(path, "rb") as handle:
		for chunk in pd.read_csv(handle, dtype=str, keep_default_na=False, chunksize=CHUNK_ROWS):
			chunks.append(chunk)
			progress(min(handle.tell() / size, 1))
	data = (pd.concat(chunks, ignore_index=True) if chunks else pd.read_csv(path, dtype=str, nrows=0)).replace("", None)
	return data.drop_duplicates(subset=key).set_index(key) if key else data


def shared_fields(a_path: Path, b_path: Path) -> list[str]:
	header_b = set(pd.read_csv(b_path, nrows=0).columns)
	return [f for f in pd.read_csv(a_path, nrows=0).columns if f in header_b]


def run(a_path: Path, b_path: Path, key: str | None = ID_FIELD_NAME, ignore: list[str] = (), out: Path | None = None, txt_out: Path | None = None, progress: Progress = lambda fraction, stage: None) -> dict:
	key = key if key in shared_fields(a_path, b_path) else None
	a = load(a_path, key, lambda f: progress(0.4 * f, f"Loading A: {a_path.name}"))
	b = load(b_path, key, lambda f: progress(0.4 + 0.4 * f, f"Loading B: {b_path.name}"))
	notes = [f"A: {a_path.name} ({len(a):,} rows)", f"B: {b_path.name} ({len(b):,} rows)", f"Rows matched by: {key or 'row order'}"]

	only_a = [f for f in a.columns if f not in b.columns]
	only_b = [f for f in b.columns if f not in a.columns]
	if only_a or only_b:
		notes.append("\nFIELD MISMATCH - rejected from output:")
		notes += [f"  only in A: {f}" for f in only_a] + [f"  only in B: {f}" for f in only_b]

	shared = a.index.intersection(b.index)
	if len(shared) < max(len(a), len(b)):
		notes.append(f"\nRows only in A: {len(a.index.difference(shared)):,}, only in B: {len(b.index.difference(shared)):,} (excluded)")
	a, b = a.loc[shared], b.loc[shared]

	output = pd.DataFrame(index=a.index)
	type_mismatches = []
	fields = []
	kinds = {}
	numbers = {}
	candidates = [f for f in a.columns if f in b.columns]
	for i, field in enumerate(candidates):
		progress(0.8 + 0.15 * i / len(candidates), f"Comparing {field}")
		kind_a, kind_b = field_type(a[field]), field_type(b[field])
		if kind_a and kind_b and kind_a != kind_b:
			type_mismatches.append(f"  {field}: A={kind_a}, B={kind_b}")
			continue
		kind = kinds[field] = kind_a or kind_b or "string"
		parsed_a, parsed_b = parse(a[field], kind), parse(b[field], kind)
		output[field] = compare(parsed_a, parsed_b, kind)
		if kind in ("int", "real") and field not in ignore:
			numbers[field] = (kind, parsed_a, parsed_b)
		counts = output[field].replace("", "both null").value_counts()
		fields.append({"field": field, "kind": kind, "ignored": field in ignore, "counts": {k: int(v) for k, v in counts.items()}})

	if type_mismatches:
		notes += ["\nTYPE MISMATCH - rejected from output:"] + type_mismatches
	unknown = [f for f in ignore if f not in output.columns]
	if unknown:
		notes.append("\nIgnored fields not found: " + ", ".join(unknown))

	progress(0.95, "Building summary")
	report = {"notes": notes, "fields": fields, "tables": overview(output.drop(columns=list(ignore), errors="ignore"), kinds, key) + top_diffs(numbers, key)}

	progress(0.97, "Writing diff CSV")
	out = out or a_path.with_name(f"{a_path.stem}_vs_{b_path.stem}.csv")
	output.rename_axis(key or "row").reset_index().to_csv(out, index=False)
	txt_out = txt_out or out.with_suffix(".txt")
	report["out"], report["txt_out"] = str(out), str(txt_out)
	txt_out.write_text("\n".join(report_text(report)), encoding="utf-8")
	progress(1, "Done")
	return report


def report_text(report: dict) -> list[str]:
	lines = report["notes"] + ["\nCompared fields:"] + [
		f"  {f['field']} [{f['kind']}]{' [ignored]' * f['ignored']}: " + ", ".join(f"'{k}': {v:,}" for k, v in f["counts"].items())
		for f in report["fields"]
	]
	lines += ["\n" + "=" * 60, "OVERVIEW", "=" * 60]
	for t in report["tables"]:
		lines += [f"\n{t['title']}:"] + table(t["headers"], t["rows"])
		if "histogram" in t:
			peak = max(n for _, n, _ in t["histogram"]) or 1
			lines += ["  Diff distribution:"] + [f"  {label:>24} | {n:>9,} {'#' * (n and max(1, round(30 * n / peak)))}" for label, n, _ in t["histogram"]]
	return lines


def main() -> None:
	parser = argparse.ArgumentParser(description="Field-by-field diff of two report CSVs.")
	parser.add_argument("a", type=Path)
	parser.add_argument("b", type=Path)
	parser.add_argument("--key", default=ID_FIELD_NAME, help="column used to match rows; falls back to row order if missing")
	parser.add_argument("--out", type=Path, help="defaults to <a>_vs_<b>.csv next to a")
	parser.add_argument("--ignore", nargs="+", default=[], metavar="FIELD", help="fields whose changes are expected; excluded from the overview")
	args = parser.parse_args()

	report = run(args.a, args.b, args.key, args.ignore, args.out)
	print("\n".join(report_text(report)))
	print(f"\nWrote {report['out']} and {report['txt_out']}")


if __name__ == "__main__":
	main()
