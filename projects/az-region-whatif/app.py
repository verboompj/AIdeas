"""Local, subscription-targeted Azure service/SKU availability checks."""

import argparse
import atexit
import copy
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from catalogue import Catalogue
from inventory import Inventory
from quota import Quotas


ROOT = Path(__file__).resolve().parent
MAX_BODY = 12 * 1024 * 1024
MAX_FILES = 500
SOURCE_EXTENSIONS = {".bicep", ".bicepparam", ".json"}
IGNORED_DIRS = {".git", ".local", ".terraform", "node_modules", ".venv", "venv"}
CAPACITY_NOTE = "Live allocation capacity is not exposed or guaranteed by these catalog checks."
CATALOGUE_NOTE = "Automatic service-region checks, provider SKU catalogue discovery and Compute/App Service lookups. Zone-only restrictions are regional passes with visible zonal remarks, not verified zonal placement. Labeled Microsoft documentation rules supplement selected SKUs. Missing or unsupported Azure evidence remains unknown; no per-service setup is required."
QUOTA_NOTE = "Live subscription/region usage and limits where Azure exposes a usable counter. Available = max(limit - used, 0). Supported services may be green with 'Quota not verified'; this does not establish quota headroom. Shared quotas are not additive; requested quantities and service-specific constraints remain unverified."


class AppError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class CliError(AppError):
    def __init__(self, message, details=None):
        super().__init__(message, 502)
        self.details = details or {"message": message}


def decode_cli_error(text):
    cleaned = re.sub(r"^ERROR:\s*", "", text.strip())
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            error = parsed.get("error", parsed)
            if isinstance(error, dict):
                return error
    except json.JSONDecodeError:
        pass
    match = re.search(r"\(([A-Za-z][A-Za-z0-9]+)\)", cleaned)
    return {"code": match[1] if match else "CliError", "message": cleaned}


def cli_command():
    executable = shutil.which("az")
    if not executable:
        return None
    path = Path(executable)
    if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat"}:
        python = path.parent.parent / "python.exe"
        return [str(python), "-I", "-m", "azure.cli"] if python.is_file() else None
    return [executable]


class AzureCli:
    def __init__(self):
        self.command = cli_command()
        self.env = os.environ.copy()
        self.env.update(
            AZURE_CORE_COLLECT_TELEMETRY="false", AZURE_CORE_NO_COLOR="true",
            AZURE_EXTENSION_USE_DYNAMIC_INSTALL="no", PYTHONIOENCODING="utf-8",
        )

    def run(self, args, timeout=180):
        if not self.command:
            raise AppError("Azure CLI was not found. Install it, then restart this application.", 503)
        try:
            result = subprocess.run(
                self.command + args + ["--only-show-errors", "--output", "json"],
                env=self.env, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CliError("Azure CLI timed out; this catalog check is unverified.") from exc
        except OSError as exc:
            raise CliError(f"Unable to start Azure CLI: {exc}") from exc
        if result.returncode:
            details = decode_cli_error(result.stderr or result.stdout)
            raise CliError(str(details.get("message", details)), details)
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise CliError("Azure CLI returned a non-JSON catalog response.") from exc

    def status(self):
        account = None
        if self.command:
            accounts = self.run(["account", "list"])
            account = next((item for item in accounts if item.get("isDefault")), None)
            if not account and accounts:
                account = accounts[0]
        return {
            "cliAvailable": self.command is not None, "signedIn": account is not None,
            "account": account, "profile": "existing",
            "login": {"running": False, "message": "", "error": None},
        }


def relative_path(value):
    if not isinstance(value, str) or not value:
        raise AppError("A non-empty relative file path is required.")
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or any(
        part == ".." or ":" in part or "\x00" in part
        or part.endswith((" ", "."))
        or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", part, re.I)
        for part in path.parts
    ):
        raise AppError("File paths must remain inside the selected source directory.")
    return Path(*path.parts)


def resolve_file(root, name):
    path = (root / relative_path(name)).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise AppError("The selected file is missing or outside the source directory.")
    return path


def require_subscription(value):
    if not isinstance(value, str):
        raise AppError("Select an Azure subscription UUID.")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise AppError("Select an Azure subscription UUID.") from exc

class Application:
    def __init__(self, cli):
        self.cli = cli
        self.token = secrets.token_urlsafe(32)
        self.temp = tempfile.TemporaryDirectory(prefix="az-region-whatif-")
        self.workspace = Path(self.temp.name)
        self.sources = {}
        self.jobs = {}
        self.lock = threading.Lock()
        self.check_lock = threading.Lock()

    def close(self):
        self.temp.cleanup()

    def list_locations(self, subscription):
        response = self.cli.run([
            "rest", "--method", "get",
            "--url", f"/subscriptions/{subscription}/locations?api-version=2022-12-01",
            "--subscription", subscription,
        ])
        if not isinstance(response, dict) or not isinstance(response.get("value"), list):
            raise CliError("Azure returned an unsupported location-list response.")
        return response["value"]

    def inspect(self, data):
        if ("path" in data) == ("files" in data):
            raise AppError("Choose either a local path or uploaded files.")
        source_id = uuid4().hex
        if "files" in data:
            files = data["files"]
            if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
                raise AppError(f"Upload between 1 and {MAX_FILES} Bicep/JSON files.")
            root = self.workspace / source_id
            root.mkdir()
            seen = set()
            for item in files:
                if not isinstance(item, dict):
                    raise AppError("Each uploaded file needs a path and UTF-8 content.")
                name = relative_path(item.get("path"))
                if name.suffix.lower() not in SOURCE_EXTENSIONS:
                    raise AppError("Uploads support .bicep, .bicepparam and .json files only.")
                key = str(name).casefold()
                if key in seen:
                    raise AppError("Duplicate upload paths are not allowed.")
                seen.add(key)
                if not isinstance(item.get("content"), str):
                    raise AppError("Uploaded file content must be UTF-8 text.")
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(item["content"], encoding="utf-8")
        else:
            value = data["path"]
            if not isinstance(value, str) or not value.strip():
                raise AppError("Enter a local file or repository/folder path.")
            path = Path(value).expanduser().resolve()
            if not path.exists():
                raise AppError("The local path does not exist.")
            root = path if path.is_dir() else path.parent
        templates, parameter_files, warnings = [], [], []
        count = 0
        for directory, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = [name for name in dirs if name not in IGNORED_DIRS and not (Path(directory) / name).is_symlink()]
            for name in names:
                candidate = Path(directory) / name
                if candidate.suffix.lower() not in SOURCE_EXTENSIONS:
                    continue
                count += 1
                if count > MAX_FILES:
                    raise AppError(f"More than {MAX_FILES} candidate files. Select a smaller folder.")
                if candidate.is_symlink() or not candidate.resolve().is_relative_to(root.resolve()):
                    warnings.append(f"Skipped external or symbolic-link file: {candidate.name}")
                    continue
                relative = candidate.relative_to(root).as_posix()
                if candidate.suffix.lower() == ".bicepparam":
                    parameter_files.append(relative)
                elif candidate.suffix.lower() == ".bicep":
                    templates.append(relative)
                else:
                    try:
                        document = json.loads(candidate.read_text(encoding="utf-8-sig"))
                    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                        warnings.append(f"Could not inspect {relative}: {exc}")
                        continue
                    if not isinstance(document, dict):
                        continue
                    if "resources" in document:
                        templates.append(relative)
                    elif "parameters" in document:
                        parameter_files.append(relative)
        if not templates:
            raise AppError("No Bicep or ARM JSON entry points found. Terraform is not supported yet.")
        with self.lock:
            self.sources[source_id] = {"root": root}
        return {"sourceId": source_id, "templates": sorted(templates),
                "parameterFiles": sorted(parameter_files), "warnings": warnings}

    def inventory(self, data):
        source_id = data.get("sourceId")
        with self.lock:
            source = self.sources.get(source_id) if isinstance(source_id, str) else None
        if not source:
            raise AppError("Inspect a source before checking its service inventory.")
        name = data.get("template")
        resolve_file(source["root"], name)
        parameter_file = data.get("parametersFile")
        if parameter_file:
            resolve_file(source["root"], parameter_file)
        parameter = data.get("locationParameter") or "location"
        if not isinstance(parameter, str):
            raise AppError("Enter a location field name.")
        try:
            return Inventory(source["root"]).read(name, parameter_file, parameter)
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            raise AppError(f"Could not extract service inventory: {exc}", 422) from exc

    def configuration_region(self, data):
        inventory = self.inventory(data)
        if not inventory["region"]:
            raise AppError("Configured location is unresolved. Select a manual region override.", 422)
        return {"region": inventory["region"], "source": inventory["regionSource"]}

    def start_check(self, data):
        subscription = require_subscription(data.get("subscription"))
        alternatives = data.get("alternatives", [])
        if not isinstance(alternatives, list) or len(alternatives) > 2:
            raise AppError("Select at most two comparison regions.")
        regions = [data.get("region")] + alternatives
        if any(not isinstance(region, str) or not re.fullmatch(r"[a-z][a-z0-9]{0,62}", region) for region in regions):
            raise AppError("Select valid Azure region identifiers.")
        if len(set(regions)) != len(regions):
            raise AppError("Target and alternative regions must be different.")
        inventory = self.inventory(data)
        if not self.check_lock.acquire(blocking=False):
            raise AppError("An availability check is already running.", 409)
        job_id = uuid4().hex
        with self.lock:
            self.jobs[job_id] = {"id": job_id, "status": "running", "results": [], "error": None}
        threading.Thread(
            target=self._check_worker, args=(job_id, inventory, subscription, regions), daemon=True,
        ).start()
        return job_id

    def _check_worker(self, job_id, inventory, subscription, regions):
        try:
            offered = {item["name"] for item in self.list_locations(subscription)}
            if not set(regions).issubset(offered):
                raise AppError("A selected region is not listed for this subscription.")
            catalogue = Catalogue(self.cli, subscription, CliError)
            quotas = Quotas(catalogue)
            for region in regions:
                services = [quotas.assess(catalogue.assess(item, region), region) for item in inventory["services"]]
                statuses = {item["status"] for item in services}
                status = (
                    "blocked" if "blocked" in statuses
                    else "unknown" if not services or inventory["warnings"] or "unknown" in statuses
                    else "passed"
                )
                result = {
                    "region": region, "status": status,
                    "summary": {
                        "passed": "Checked regional attributes are supported; review any zonal restrictions. Quota headroom is shown where verified; other services are marked 'Quota not verified'. This does not establish zonal eligibility, deployment capacity or requested-quantity fit.",
                        "blocked": "A checked attribute is unavailable/restricted or a matched quota counter is exhausted.",
                        "unknown": "Some regional support or source-inventory evidence could not be verified; see the individual checks.",
                    }[status],
                    "checkedAt": datetime.now(timezone.utc).isoformat(),
                    "details": {"services": services, "quotas": quotas.regional_reports(region)},
                    "coverage": {"catalogue": CATALOGUE_NOTE, "quota": QUOTA_NOTE, "liveCapacity": CAPACITY_NOTE},
                    "warnings": inventory["warnings"] + ([] if services else ["No service declarations could be identified."]),
                }
                with self.lock:
                    self.jobs[job_id]["results"].append(result)
            with self.lock:
                self.jobs[job_id]["status"] = "completed"
        except (AppError, OSError, ValueError, TypeError, KeyError) as exc:
            with self.lock:
                self.jobs[job_id].update(status="failed", error=str(exc))
        finally:
            self.check_lock.release()

    def get_job(self, job_id):
        with self.lock:
            if job_id not in self.jobs:
                raise AppError("Availability job not found.", 404)
            return copy.deepcopy(self.jobs[job_id])


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            # Windows SO_REUSEADDR can let two app instances share one port.
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def send_content(self, status, content, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self'; style-src 'self'; "
                             "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                             "base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(content)

        def send_json(self, status, data):
            self.send_content(status, json.dumps(data).encode(), "application/json; charset=utf-8")

        def guard(self, api):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != origin.removeprefix("http://"):
                raise AppError("Invalid host. Open the printed 127.0.0.1 application URL.", 403)
            if self.headers.get("Origin") and self.headers["Origin"] != origin:
                raise AppError("Cross-origin requests are not allowed.", 403)
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                raise AppError("Cross-site requests are not allowed.", 403)
            if api and not secrets.compare_digest(self.headers.get("X-Session-Token", ""), app.token):
                raise AppError("Invalid session token. Reload the local application.", 403)

        def do_GET(self):
            self.handle_request(False)

        def do_POST(self):
            self.handle_request(True)

        def handle_request(self, post):
            try:
                url = urlsplit(self.path)
                self.guard(url.path.startswith("/api/"))
                if post:
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                        raise AppError("Send requests as application/json.", 415)
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                    except ValueError as exc:
                        raise AppError("Invalid request length.") from exc
                    if not 0 < length <= MAX_BODY:
                        raise AppError("JSON requests must be no larger than 12 MiB.", 413)
                    try:
                        data = json.loads(self.rfile.read(length))
                    except (UnicodeError, json.JSONDecodeError) as exc:
                        raise AppError("Invalid JSON request.") from exc
                    if not isinstance(data, dict):
                        raise AppError("The request must be a JSON object.")
                    self.route_post(url.path, data)
                else:
                    self.route_get(url.path, parse_qs(url.query))
            except AppError as exc:
                self.send_json(exc.status, {"error": str(exc)})
            except (OSError, ValueError, TypeError, KeyError) as exc:
                print(f"Request failed: {type(exc).__name__}", file=sys.stderr)
                self.send_json(500, {"error": f"Local application error: {exc}"})

        def route_get(self, path, query):
            if path == "/api/status":
                return self.send_json(200, app.cli.status())
            if path == "/api/subscriptions":
                return self.send_json(200, {"subscriptions": app.cli.run(["account", "list"])})
            if path == "/api/locations":
                subscription = require_subscription(query.get("subscription", [None])[0])
                return self.send_json(200, {"locations": app.list_locations(subscription)})
            if path.startswith("/api/jobs/"):
                return self.send_json(200, app.get_job(path.rsplit("/", 1)[1]))
            assets = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            }
            if path not in assets:
                raise AppError("Not found.", 404)
            filename, content_type = assets[path]
            content = (ROOT / "static" / filename).read_bytes()
            if filename == "index.html":
                content = content.replace(b"__SESSION_TOKEN__", app.token.encode())
            self.send_content(200, content, content_type)

        def route_post(self, path, data):
            if path == "/api/inventory":
                return self.send_json(200, app.inventory(data))
            if path == "/api/configuration-region":
                return self.send_json(200, app.configuration_region(data))
            if path == "/api/inspect":
                return self.send_json(200, app.inspect(data))
            if path == "/api/check":
                return self.send_json(202, {"jobId": app.start_check(data)})
            raise AppError("Not found.", 404)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    app = Application(AzureCli())
    atexit.register(app.close)
    try:
        server = LocalServer(("127.0.0.1", args.port), make_handler(app))
    except OSError as exc:
        parser.exit(1, f"Cannot start the local server: {exc}. Stop the existing instance or choose another port.\n")
    print(f"Azure Region Preflight: http://127.0.0.1:{server.server_port}/", flush=True)
    print("Local only. Catalog and quota reads only; no compilation or deployment validation.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Azure Region Preflight.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
