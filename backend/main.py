import contextlib
import io
import json
import queue
import sys
import threading
import time
import traceback
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from autonomous_agent import run as run_autonomous_agent


HOST = "127.0.0.1"
PORT = 8000
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

JOBS = {}
JOBS_LOCK = threading.Lock()


class JobWriter(io.TextIOBase):
	def __init__(self, job_id):
		self.job_id = job_id
		self.buffer = ""

	def write(self, text):
		if not text:
			return 0

		self.buffer += text
		while "\n" in self.buffer:
			line, self.buffer = self.buffer.split("\n", 1)
			emit_log(self.job_id, line)
		return len(text)

	def flush(self):
		if self.buffer.strip():
			emit_log(self.job_id, self.buffer)
		self.buffer = ""


def now_ts():
	return time.time()


def emit_log(job_id, line):
	clean_line = str(line).rstrip("\r")
	if clean_line == "":
		return

	with JOBS_LOCK:
		job = JOBS.get(job_id)
		if not job:
			return

		payload = {
			"type": "log",
			"ts": now_ts(),
			"line": clean_line,
		}
		job["logs"].append(payload)

		# Keep memory bounded for long runs.
		if len(job["logs"]) > 3000:
			job["logs"] = job["logs"][-3000:]

		for subscriber in list(job["subscribers"]):
			subscriber.put(payload)


def emit_status(job_id, status, error_message=None):
	with JOBS_LOCK:
		job = JOBS.get(job_id)
		if not job:
			return

		job["status"] = status
		if status in {"completed", "failed"}:
			job["finished_at"] = now_ts()
		if error_message:
			job["error"] = error_message

		payload = {
			"type": "status",
			"ts": now_ts(),
			"status": status,
			"error": job.get("error"),
		}
		for subscriber in list(job["subscribers"]):
			subscriber.put(payload)


def run_job(job_id):
	emit_status(job_id, "running")
	writer = JobWriter(job_id)

	with JOBS_LOCK:
		repo_url = JOBS[job_id]["repo_url"]

	original_argv = list(sys.argv)
	try:
		sys.argv = ["autonomous_agent.py", repo_url]
		with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
			run_autonomous_agent()
		writer.flush()
		emit_status(job_id, "completed")
	except Exception as exc:
		writer.flush()
		emit_log(job_id, f"❌ Unhandled error: {exc}")
		emit_log(job_id, traceback.format_exc())
		emit_status(job_id, "failed", str(exc))
	finally:
		sys.argv = original_argv


class Handler(BaseHTTPRequestHandler):
	def do_OPTIONS(self):
		self.send_response(HTTPStatus.NO_CONTENT)
		self.send_header("Access-Control-Allow-Origin", "*")
		self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
		self.send_header("Access-Control-Allow-Headers", "Content-Type")
		self.end_headers()

	def do_GET(self):
		if self.path.startswith("/api/jobs/") and self.path.endswith("/stream"):
			return self.handle_job_stream()

		if self.path.startswith("/api/jobs/"):
			return self.handle_job_status()

		return self.handle_frontend_asset()

	def do_POST(self):
		if self.path == "/api/analyze":
			return self.handle_analyze()

		self.send_error(HTTPStatus.NOT_FOUND, "Endpoint not found")

	def parse_json_body(self):
		try:
			raw_len = int(self.headers.get("Content-Length", "0"))
		except ValueError:
			return None

		data = self.rfile.read(raw_len) if raw_len > 0 else b"{}"
		try:
			return json.loads(data.decode("utf-8"))
		except json.JSONDecodeError:
			return None

	def send_json(self, status, payload):
		body = json.dumps(payload).encode("utf-8")
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(body)))
		self.send_header("Access-Control-Allow-Origin", "*")
		self.end_headers()
		self.wfile.write(body)

	def handle_analyze(self):
		body = self.parse_json_body()
		if not body or "repo_url" not in body:
			return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "repo_url is required"})

		repo_url = str(body["repo_url"]).strip()
		if not repo_url.startswith("https://github.com/"):
			return self.send_json(
				HTTPStatus.BAD_REQUEST,
				{"error": "Only GitHub HTTPS URLs are supported"},
			)

		job_id = str(uuid.uuid4())
		job = {
			"id": job_id,
			"repo_url": repo_url,
			"status": "queued",
			"created_at": now_ts(),
			"started_at": now_ts(),
			"finished_at": None,
			"logs": [],
			"subscribers": [],
			"error": None,
		}

		with JOBS_LOCK:
			JOBS[job_id] = job

		thread = threading.Thread(target=run_job, args=(job_id,), daemon=True)
		thread.start()

		return self.send_json(
			HTTPStatus.ACCEPTED,
			{
				"job_id": job_id,
				"status": "queued",
			},
		)

	def handle_job_status(self):
		parts = self.path.split("/")
		if len(parts) < 4:
			return self.send_json(HTTPStatus.NOT_FOUND, {"error": "Invalid job path"})

		job_id = parts[3]
		with JOBS_LOCK:
			job = JOBS.get(job_id)

		if not job:
			return self.send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found"})

		return self.send_json(
			HTTPStatus.OK,
			{
				"id": job["id"],
				"repo_url": job["repo_url"],
				"status": job["status"],
				"error": job["error"],
				"created_at": job["created_at"],
				"started_at": job["started_at"],
				"finished_at": job["finished_at"],
				"log_count": len(job["logs"]),
			},
		)

	def handle_job_stream(self):
		parts = self.path.split("/")
		if len(parts) < 5:
			return self.send_json(HTTPStatus.NOT_FOUND, {"error": "Invalid stream path"})

		job_id = parts[3]
		with JOBS_LOCK:
			job = JOBS.get(job_id)

		if not job:
			return self.send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found"})

		self.send_response(HTTPStatus.OK)
		self.send_header("Content-Type", "text/event-stream")
		self.send_header("Cache-Control", "no-cache")
		self.send_header("Connection", "keep-alive")
		self.send_header("Access-Control-Allow-Origin", "*")
		self.end_headers()

		subscriber = queue.Queue()
		with JOBS_LOCK:
			JOBS[job_id]["subscribers"].append(subscriber)
			history = list(JOBS[job_id]["logs"])
			current_status = JOBS[job_id]["status"]
			current_error = JOBS[job_id].get("error")

		try:
			for item in history:
				self.write_sse(item["type"], item)

			self.write_sse(
				"status",
				{
					"type": "status",
					"ts": now_ts(),
					"status": current_status,
					"error": current_error,
				},
			)

			while True:
				try:
					item = subscriber.get(timeout=10)
					self.write_sse(item["type"], item)
				except queue.Empty:
					self.wfile.write(b": ping\n\n")
					self.wfile.flush()

				with JOBS_LOCK:
					status = JOBS[job_id]["status"]

				if status in {"completed", "failed"} and subscriber.empty():
					break

		except (BrokenPipeError, ConnectionResetError):
			pass
		finally:
			with JOBS_LOCK:
				if subscriber in JOBS[job_id]["subscribers"]:
					JOBS[job_id]["subscribers"].remove(subscriber)

	def write_sse(self, event_name, payload):
		data = json.dumps(payload)
		message = f"event: {event_name}\ndata: {data}\n\n".encode("utf-8")
		self.wfile.write(message)
		self.wfile.flush()

	def handle_frontend_asset(self):
		request_path = self.path
		if request_path == "/":
			return self.send_file(FRONTEND_DIR / "index.html", "text/html; charset=utf-8")

		if request_path == "/app.js":
			return self.send_file(FRONTEND_DIR / "app.js", "application/javascript; charset=utf-8")

		if request_path == "/styles.css":
			return self.send_file(FRONTEND_DIR / "styles.css", "text/css; charset=utf-8")

		self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

	def send_file(self, path, content_type):
		if not path.exists() or not path.is_file():
			return self.send_error(HTTPStatus.NOT_FOUND, "File not found")

		body = path.read_bytes()
		self.send_response(HTTPStatus.OK)
		self.send_header("Content-Type", content_type)
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)


def serve():
	server = ThreadingHTTPServer((HOST, PORT), Handler)
	print(f"UI server running on http://{HOST}:{PORT}")
	server.serve_forever()


if __name__ == "__main__":
	serve()
