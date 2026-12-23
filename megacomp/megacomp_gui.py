"""Local browser UI for megacomp.

Usage:
	python megacomp_gui.py [--dir FOLDER] [--port 8765]

Lists the CSVs in FOLDER/inputs_csv (FOLDER defaults to this script's folder), runs megacomp.run
in a background thread and shows progress and the summary tables. Writes the diff CSV to
FOLDER/outputs_csv and the text report to FOLDER/outputs_txt.

Every run is appended to FOLDER/megacomp_runs.jsonl (config, input modification times, report).
A compare with the same config, unchanged input timestamps and existing outputs reuses that report.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
import traceback
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import megacomp


PAGE = Path(__file__).with_name("megacomp_gui.html")
jobs: dict[str, dict] = {}


def make_handler(root: Path) -> type[BaseHTTPRequestHandler]:
	inputs, outputs_csv, outputs_txt = root / "inputs_csv", root / "outputs_csv", root / "outputs_txt"
	run_log = root / "megacomp_runs.jsonl"
	log_lock = threading.Lock()

	def report_path(name: str) -> Path:
		path = (inputs / name).resolve()
		if path.parent != inputs or path.suffix.lower() != ".csv" or not path.is_file():
			raise ValueError(f"Not a report in {inputs}: {name}")
		return path

	def outputs_modified(report: dict) -> list[int | None]:
		return [Path(report[k]).stat().st_mtime_ns if Path(report[k]).is_file() else None for k in ("out", "txt_out")]

	def cached(config: dict) -> dict | None:
		if not run_log.is_file():
			return None
		for line in reversed(run_log.read_text(encoding="utf-8").splitlines()):
			try:
				entry = json.loads(line)
			except json.JSONDecodeError:
				continue
			if entry.get("config") == config and entry.get("outputs_modified") == outputs_modified(entry["report"]):
				return entry
		return None

	def start(job: dict, a: Path, b: Path, key: str | None, ignore: list[str], name: str, force: bool) -> None:
		def progress(fraction: float, stage: str) -> None:
			job.update(progress=fraction, stage=stage)
		try:
			config = {
				"a": a.name, "a_modified": a.stat().st_mtime_ns, "b": b.name, "b_modified": b.stat().st_mtime_ns,
				"key": key, "ignore": sorted(ignore), "name": name,
			}
			entry = None if force else cached(config)
			if entry:
				job.update(progress=1, stage=f"Loaded cached report from {entry['ran_at']} (both CSVs unchanged since)")
				job["report"] = {**entry["report"], "cached_at": entry["ran_at"]}
			else:
				outputs_csv.mkdir(exist_ok=True)
				outputs_txt.mkdir(exist_ok=True)
				started = time.time()
				job["report"] = megacomp.run(a, b, key, ignore, outputs_csv / f"{name}.csv", outputs_txt / f"{name}.txt", progress)
				entry = {"ran_at": datetime.now().isoformat(timespec="seconds"), "seconds": round(time.time() - started, 1), "config": config, "outputs_modified": outputs_modified(job["report"]), "report": job["report"]}
				with log_lock, run_log.open("a", encoding="utf-8") as log:
					log.write(json.dumps(entry) + "\n")
		except Exception as error:
			job["error"] = f"{error}\n\n{traceback.format_exc()}"
		job["done"] = True

	class Handler(BaseHTTPRequestHandler):
		def send(self, body: object, status: int = 200, content_type: str = "application/json") -> None:
			data = body if isinstance(body, bytes) else json.dumps(body).encode()
			self.send_response(status)
			self.send_header("Content-Type", content_type)
			self.send_header("Content-Length", str(len(data)))
			self.end_headers()
			self.wfile.write(data)

		def do_GET(self) -> None:
			url = urlparse(self.path)
			query = {k: v[0] for k, v in parse_qs(url.query).items()}
			try:
				if url.path == "/":
					self.send(PAGE.read_bytes(), content_type="text/html; charset=utf-8")
				elif url.path == "/api/files":
					self.send({"folder": str(inputs), "files": sorted(p.name for p in inputs.glob("*.csv"))})
				elif url.path == "/api/fields":
					self.send({"fields": megacomp.shared_fields(report_path(query["a"]), report_path(query["b"])), "default": megacomp.ID_FIELD_NAME})
				elif url.path == "/api/status":
					self.send(jobs[query["id"]])
				else:
					self.send({"error": "not found"}, 404)
			except Exception as error:
				self.send({"error": str(error)}, 400)

		def do_POST(self) -> None:
			if self.path != "/api/compare":
				return self.send({"error": "not found"}, 404)
			try:
				body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
				a, b = report_path(body["a"]), report_path(body["b"])
				name = re.sub(r'[<>:"/\\|?*]', "_", body.get("name", "")).strip(" .") or f"{a.stem}_vs_{b.stem}"
			except Exception as error:
				return self.send({"error": str(error)}, 400)
			job_id = uuid.uuid4().hex
			jobs[job_id] = {"progress": 0, "stage": "Starting", "done": False, "error": None, "report": None}
			threading.Thread(target=start, args=(jobs[job_id], a, b, body.get("key") or None, body.get("ignore", []), name, bool(body.get("force"))), daemon=True).start()
			self.send({"id": job_id})

		def log_message(self, *args) -> None:
			pass

	return Handler


def main() -> None:
	parser = argparse.ArgumentParser(description="Browser UI for megacomp.")
	parser.add_argument("--dir", type=Path, default=Path(__file__).parent, help="folder holding inputs_csv/, outputs_csv/ and outputs_txt/")
	parser.add_argument("--port", type=int, default=8765)
	args = parser.parse_args()

	server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.dir.resolve()))
	url = f"http://127.0.0.1:{args.port}/"
	print(f"megacomp UI at {url} (Ctrl+C to stop)")
	webbrowser.open(url)
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		pass


if __name__ == "__main__":
	main()
