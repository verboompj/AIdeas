"""Local, subscription-targeted Azure deployment preflight."""

from __future__ import annotations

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


ROOT = Path(__file__).resolve().parent
MAX_BODY = 12 * 1024 * 1024
MAX_FILES = 500
SOURCE_EXTENSIONS = {".bicep", ".bicepparam", ".json"}
IGNORED_DIRS = {".git", ".local", ".terraform", "node_modules", ".venv", "venv"}
CAPACITY_NOTE = "Unknown: validation does not reserve or guarantee live allocation capacity."
PROVIDER_NOTE = (
    "Azure resource-provider preflight only. Coverage varies by provider; "
    "no independent SKU, quota, runtime or dependency verification."
)


class AppError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class CliError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message, 502)
        self.details = details or {"message": message}


def decode_cli_error(text: str) -> dict:
    text = text.strip()
    cleaned = re.sub(r"^ERROR:\s*", "", text)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed.get("error", parsed)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\(([A-Za-z][A-Za-z0-9]+)\)", cleaned)
    return {"code": match.group(1) if match else "CliError", "message": cleaned}


def cli_command() -> list[str] | None:
    executable = shutil.which("az")
    if not executable:
        return None
    path = Path(executable)
    if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat"}:
        # Invoke the bundled interpreter, not cmd.exe with user-controlled paths.
        python = path.parent.parent / "python.exe"
        if not python.is_file():
            return None
        return [str(python), "-I", "-m", "azure.cli"]
    return [executable]


class AzureCli:
    def __init__(self):
        self.command = cli_command()
        self.env = os.environ.copy()
        self.env.update(
            AZURE_CORE_COLLECT_TELEMETRY="false",
            AZURE_CORE_NO_COLOR="true",
            AZURE_EXTENSION_USE_DYNAMIC_INSTALL="no",
            AZURE_BICEP_USE_BINARY_FROM_PATH="true",
            PYTHONIOENCODING="utf-8",
        )
        compiler_name = "bicep.exe" if os.name == "nt" else "bicep"
        original_config = Path(os.environ.get("AZURE_CONFIG_DIR", Path.home() / ".azure"))
        compiler_dir = original_config / "bin"
        if not shutil.which("bicep") and (compiler_dir / compiler_name).is_file():
            self.env["PATH"] = str(compiler_dir) + os.pathsep + self.env.get("PATH", "")

    def require(self):
        if not self.command:
            raise AppError(
                "Azure CLI was not found. Install Azure CLI, then restart this application.",
                503,
            )

    def run(self, args: list[str], timeout: int = 180, expect_json: bool = True):
        self.require()
        try:
            result = subprocess.run(
                self.command + args + ["--only-show-errors", "--output", "json"],
                env=self.env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CliError(
                "Azure CLI timed out. The check is unverified; retry when Azure is responsive."
            ) from exc
        except OSError as exc:
            raise CliError(f"Unable to start Azure CLI: {exc}") from exc
        if result.returncode:
            detail = decode_cli_error(result.stderr or result.stdout)
            raise CliError(str(detail.get("message", detail)), detail)
        if not expect_json:
            return result.stdout
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise CliError("Azure CLI returned a non-JSON response; the check is unverified.") from exc

    def status(self) -> dict:
        account = None
        if self.command:
            accounts = self.run(["account", "list"])
            account = next((a for a in accounts if a.get("isDefault")), None)
            if not account and accounts:
                account = accounts[0]
        return {
            "cliAvailable": self.command is not None,
            "signedIn": account is not None,
            "account": account,
            "profile": "existing",
            "login": {"running": False, "message": "", "error": None},
        }


def relative_path(value: str) -> Path:
    if not isinstance(value, str) or not value:
        raise AppError("A non-empty relative file path is required.")
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(
        part in {"..", "."} or ":" in part or "\x00" in part
        for part in path.parts
    ):
        raise AppError("File paths must remain inside the selected source directory.")
    if any(part.endswith((" ", ".")) for part in path.parts):
        raise AppError("File paths cannot end in spaces or dots.")
    if any(re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", p, re.I) for p in path.parts):
        raise AppError("Reserved device names are not accepted as upload paths.")
    return Path(*path.parts)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AppError(f"Cannot read JSON file {path.name}: {exc}") from exc
    if not isinstance(value, dict):
        raise AppError(f"{path.name} must contain a JSON object.")
    return value


def deployment_scope(document: dict) -> str:
    schema = str(document.get("$schema", "")).lower()
    if "subscriptiondeploymenttemplate" in schema:
        return "subscription"
    if "managementgroupdeploymenttemplate" in schema or "tenantdeploymenttemplate" in schema:
        raise AppError("Only resource-group and subscription deployment scopes are supported.")
    return "resourceGroup"


def preview_bicep_region(path: Path, entrypoint: Path, parameter: str) -> tuple[bool, str | None]:
    content = path.read_text(encoding="utf-8-sig")
    if "'''" in content or "${" in content:
        return False, None
    tokens = re.compile(r"'(?:\\.|[^'\\])*'|//[^\n]*|/\*[\s\S]*?\*/")
    content = tokens.sub(
        lambda match: match[0] if match[0].startswith("'")
        else re.sub(r"[^\n]", " ", match[0]),
        content,
    )
    if re.search(r"^\s*(extends|import)\b", content, re.M):
        return False, None
    using = re.search(r"^\s*using\s+(?:'([^']+)'|(none))\s*$", content, re.M)
    if not using:
        return False, None
    if using[1] and (path.parent / using[1]).resolve() != entrypoint.resolve():
        return False, None
    declaration = rf"^\s*param\s+{re.escape(parameter)}\s*="
    if not re.search(declaration, content, re.M):
        return True, None
    literal = re.search(declaration + r"\s*'([a-z][a-z0-9]{0,62})'\s*$", content, re.M)
    return (True, literal[1]) if literal else (False, None)


def resolve_file(root: Path, name: str) -> Path:
    path = (root / relative_path(name)).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise AppError("The selected file is missing or outside the source directory.")
    return path


def arm_value(value, parameters: dict, variables: dict, group_location: str, depth: int = 0):
    if depth > 20 or not isinstance(value, str) or not value.startswith("["):
        return value if depth <= 20 else None
    match = re.fullmatch(r"\[\s*(parameters|variables)\('([^']+)'\)\s*\]", value, re.I)
    if match:
        values = parameters if match[1].lower() == "parameters" else variables
        return arm_value(values.get(match[2]), parameters, variables, group_location, depth + 1)
    if re.fullmatch(r"\[\s*resourceGroup\(\)\.location\s*\]", value, re.I):
        return group_location
    return None


def check_locations(template: dict, supplied: dict, region: str, group_location: str) -> list[str]:
    """Conservatively identify locations a parameter override cannot verify."""
    warnings = []

    def visit(document: dict, incoming: dict, scope_location: str, prefix: str = ""):
        definitions = document.get("parameters", {})
        if not isinstance(definitions, dict):
            warnings.append(f"{prefix or 'Template'} has unsupported parameter definitions.")
            return
        values = {
            name: definition.get("defaultValue")
            for name, definition in definitions.items()
            if isinstance(definition, dict)
        }
        values.update(incoming)
        variables = document.get("variables", {})
        if not isinstance(variables, dict):
            warnings.append(f"{prefix or 'Template'} has unsupported variable definitions.")
            variables = {}
        resources = document.get("resources", [])
        if isinstance(resources, dict):
            resources = list(resources.values())
        if not isinstance(resources, list):
            warnings.append(f"{prefix or 'Template'} has an unsupported resource collection.")
            return
        for index, resource in enumerate(resources):
            if not isinstance(resource, dict):
                warnings.append(f"{prefix}Resource {index} could not be inspected.")
                continue
            if resource.get("condition") is False:
                continue
            label = f"{prefix}{resource.get('name', index)}"
            resource_type = str(resource.get("type", "")).lower()
            if "location" in resource and resource_type != "microsoft.resources/deployments":
                actual = arm_value(resource["location"], values, variables, scope_location)
                if not isinstance(actual, str):
                    warnings.append(f"{label}: location expression could not be resolved locally.")
                elif actual.lower() not in {region.lower(), "global"}:
                    warnings.append(
                        f"{label}: location resolves to {actual}, not requested region {region}."
                    )
            properties = resource.get("properties", {})
            if resource_type == "microsoft.resources/deployments" and isinstance(properties, dict):
                if "templateLink" in properties:
                    warnings.append(f"{label}: linked template coverage is not verified.")
                nested = properties.get("template")
                if isinstance(nested, dict):
                    options = properties.get("expressionEvaluationOptions", {})
                    if not isinstance(options, dict) or options.get("scope") != "inner":
                        warnings.append(
                            f"{label}: nested template without explicit inner evaluation "
                            "scope is not certified."
                        )
                    if "resourceGroup" in resource or "subscriptionId" in resource:
                        warnings.append(f"{label}: cross-scope module location is not verified.")
                        nested_scope = ""
                    else:
                        nested_scope = scope_location
                    nested_parameters = properties.get("parameters", {})
                    if not isinstance(nested_parameters, dict):
                        warnings.append(f"{label}: nested parameter mapping is not verified.")
                        nested_parameters = {}
                    nested_values = {
                        name: arm_value(item.get("value"), values, variables, scope_location)
                        for name, item in nested_parameters.items()
                        if isinstance(item, dict)
                    }
                    visit(nested, nested_values, nested_scope, label + "/")
            if "resources" in resource:
                visit(
                    {"resources": resource["resources"], "variables": variables},
                    values, scope_location, label + "/",
                )

    visit(template, supplied, group_location)
    return warnings


class Application:
    def __init__(self, cli: AzureCli):
        self.cli = cli
        self.token = secrets.token_urlsafe(32)
        self.temp = tempfile.TemporaryDirectory(prefix="az-region-whatif-")
        self.workspace = Path(self.temp.name)
        self.sources: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.validation_lock = threading.Lock()

    def close(self):
        self.temp.cleanup()

    def list_locations(self, subscription: str) -> list:
        response = self.cli.run([
            "rest", "--method", "get",
            "--url", f"/subscriptions/{subscription}/locations?api-version=2022-12-01",
            "--subscription", subscription,
        ])
        if not isinstance(response, dict) or not isinstance(response.get("value"), list):
            raise CliError("Azure returned an unsupported location-list response.")
        return response["value"]

    def configuration_region(self, data: dict) -> dict:
        source_id = data.get("sourceId")
        with self.lock:
            source = self.sources.get(source_id) if isinstance(source_id, str) else None
        if not source:
            raise AppError("Inspect a source before reading its configured region.")
        name = data.get("template")
        parameter = data.get("locationParameter", "location")
        if not isinstance(parameter, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", parameter):
            raise AppError("Enter the template's location parameter name.")
        document = self.prepare_template(source, name)
        definitions = document.get("parameters", {})
        definition = definitions.get(parameter)
        if not isinstance(definition, dict):
            raise AppError(f"The template does not declare parameter '{parameter}'.", 422)
        value = definition.get("defaultValue")
        origin = "templateDefault"
        parameters_file = data.get("parametersFile")
        if parameters_file:
            path = resolve_file(source["root"], parameters_file)
            known, literal = (False, None)
            if path.suffix.lower() == ".bicepparam":
                if source["uploaded"]:
                    self.check_uploaded_bicep(source["root"])
                known, literal = preview_bicep_region(
                    path, resolve_file(source["root"], name), parameter
                )
            if known:
                if literal is not None:
                    value, origin = literal, "parameterFile"
            else:
                parameters = self.prepare_parameters(source, parameters_file, document)
                if parameter in parameters:
                    value = parameters[parameter].get("value")
                    origin = "parameterFile"
        if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9]{0,62}", value):
            raise AppError(
                f"The configured '{parameter}' region could not be resolved. Select a manual override.",
                422,
            )
        return {"region": value, "source": origin, "parameter": parameter}

    def inspect(self, data: dict) -> dict:
        if ("path" in data) == ("files" in data):
            raise AppError("Choose either a local path or uploaded files.")
        source_id = uuid4().hex
        uploaded = "files" in data
        warnings = []
        if uploaded:
            files = data["files"]
            if not isinstance(files, list) or not files or len(files) > MAX_FILES:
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
                content = item.get("content")
                if not isinstance(content, str):
                    raise AppError("Uploaded file content must be UTF-8 text.")
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
        else:
            raw_path = data["path"]
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise AppError("Enter a local file or repository/folder path.")
            path = Path(raw_path).expanduser().resolve()
            if not path.exists():
                raise AppError("The local path does not exist.")
            if not path.is_dir() and not path.is_file():
                raise AppError("The local path must be a file or directory.")
            root = path if path.is_dir() else path.parent
        templates, parameter_files, template_scopes = [], [], {}
        if not uploaded and path.is_file():
            candidates = [path]
            candidates.extend(
                item for item in root.glob("*.json") if item.resolve() != path
            )
            candidates.extend(item for item in root.rglob("*.bicepparam") if item != path)
        else:
            candidates = []
            for directory, dirs, names in os.walk(root, followlinks=False):
                dirs[:] = [
                    d for d in dirs
                    if d not in IGNORED_DIRS and not (Path(directory) / d).is_symlink()
                ]
                for name in names:
                    candidate = Path(directory) / name
                    if candidate.suffix.lower() in SOURCE_EXTENSIONS:
                        candidates.append(candidate)
                        if len(candidates) > MAX_FILES:
                            raise AppError(
                                f"More than {MAX_FILES} candidate files. Select a smaller folder."
                            )
        if len(candidates) > MAX_FILES:
            raise AppError(f"More than {MAX_FILES} candidate files. Select a smaller folder.")
        for candidate in candidates:
            if candidate.is_symlink() or not candidate.resolve().is_relative_to(root.resolve()):
                warnings.append(f"Skipped external or symbolic-link file: {candidate.name}")
                continue
            name = candidate.relative_to(root).as_posix()
            if candidate.suffix.lower() == ".bicepparam":
                parameter_files.append(name)
                continue
            if candidate.suffix.lower() == ".bicep":
                templates.append(name)
                content = candidate.read_text(encoding="utf-8-sig")
                declared_scope = re.search(r"^\s*targetScope\s*=\s*'([^']+)'", content, re.M)
                template_scopes[name] = declared_scope[1] if declared_scope else "resourceGroup"
                continue
            try:
                document = read_json(candidate)
            except AppError as exc:
                warnings.append(str(exc))
                continue
            schema = str(document.get("$schema", "")).lower()
            if "deploymentparameters" in schema:
                parameter_files.append(name)
            elif "resources" in document:
                templates.append(name)
                try:
                    template_scopes[name] = deployment_scope(document)
                except AppError:
                    template_scopes[name] = "unsupported"
        if not templates:
            raise AppError("No Bicep or ARM JSON templates found. Terraform is not supported yet.")
        with self.lock:
            self.sources[source_id] = {"root": root, "uploaded": uploaded}
        return {
            "sourceId": source_id,
            "templates": sorted(templates),
            "parameterFiles": sorted(parameter_files),
            "templateScopes": template_scopes,
            "warnings": warnings,
        }

    def prepare_template(self, source: dict, name: str) -> dict:
        path = resolve_file(source["root"], name)
        if path.suffix.lower() == ".bicep":
            if source["uploaded"]:
                self.check_uploaded_bicep(source["root"])
            self.cli.run(["bicep", "version"], expect_json=False)
            document = self.cli.run(
                ["bicep", "build", "--file", str(path), "--stdout", "--no-restore"]
            )
        elif path.suffix.lower() == ".json":
            document = read_json(path)
        else:
            raise AppError("Select a .bicep or ARM .json entry-point template.")
        if not isinstance(document, dict) or "resources" not in document:
            raise AppError("The entry point must produce an ARM template with resources.")
        if not isinstance(document.get("parameters", {}), dict):
            raise AppError("Template parameters must be an object.")
        return document

    def prepare_parameters(self, source: dict, name: str, template: dict) -> dict:
        path = resolve_file(source["root"], name)
        if path.suffix.lower() == ".bicepparam":
            if source["uploaded"]:
                self.check_uploaded_bicep(source["root"])
            self.cli.run(["bicep", "version"], expect_json=False)
            built = self.cli.run(
                ["bicep", "build-params", "--file", str(path), "--stdout", "--no-restore"]
            )
            if not isinstance(built, dict) or not isinstance(built.get("parametersJson"), str):
                raise AppError("Bicep returned an unsupported parameter compilation result.")
            if built.get("templateSpecId"):
                raise AppError("Parameter files referencing template specs are not supported.")
            bound_template = built.get("templateJson")
            if bound_template is not None and json.loads(bound_template) != template:
                raise AppError("The .bicepparam file references a different template than the selected entry point.")
            document = json.loads(built["parametersJson"])
        elif path.suffix.lower() == ".json":
            document = read_json(path)
        else:
            raise AppError("Select an ARM JSON or .bicepparam parameter file.")
        params = document.get("parameters") if isinstance(document, dict) else None
        if not isinstance(params, dict):
            raise AppError("The parameter file must contain an ARM parameters object.")
        if any(not isinstance(value, dict) for value in params.values()):
            raise AppError("Each ARM parameter must contain a value or reference object.")
        return params

    @staticmethod
    def check_uploaded_bicep(root: Path):
        for path in root.rglob("*"):
            if path.suffix.lower() not in {".bicep", ".bicepparam"}:
                continue
            content = path.read_text(encoding="utf-8-sig")
            if re.search(r"\b(load\w+|readEnvironmentVariable|getSecret|import|extension)\b", content, re.I):
                raise AppError(
                    "Uploaded Bicep cannot read files, environment variables or secrets, "
                    "or use imports or extensions. "
                    "Use a trusted local repository path for these features."
                )
            module_keywords = len(re.findall(r"\bmodule\s+\w+\s+", content))
            modules = re.findall(r"\bmodule\s+\w+\s+'([^']+)'", content)
            if module_keywords != len(modules):
                raise AppError("Uploaded Bicep module paths must be literal relative file paths.")
            for directive in ("using", "extends"):
                directive_count = len(re.findall(rf"^\s*{directive}\s+(?!none\b)", content, re.M))
                references = re.findall(rf"^\s*{directive}\s+'([^']+)'", content, re.M)
                if directive_count != len(references):
                    raise AppError("Uploaded Bicep references must be literal relative file paths.")
                modules.extend(references)
            for module in modules:
                normalized = module.replace("\\", "/")
                if ":" in normalized or "${" in normalized or PurePosixPath(normalized).is_absolute():
                    raise AppError("Uploaded Bicep references must be relative paths inside the upload.")
                target = (path.parent / normalized).resolve()
                if not target.is_relative_to(root.resolve()) or not target.is_file():
                    raise AppError("Every uploaded Bicep reference must be inside the upload.")

    def start_validation(self, data: dict) -> str:
        subscription = require_subscription(data.get("subscription"))
        resource_group = data.get("resourceGroup")
        if resource_group and (
            not isinstance(resource_group, str)
            or not re.fullmatch(r"[\w.()\-]{1,90}", resource_group)
        ):
            raise AppError("Select a valid resource group.")
        source_id = data.get("sourceId")
        with self.lock:
            source = self.sources.get(source_id) if isinstance(source_id, str) else None
        if not source:
            raise AppError("Inspect a source before running validation.")
        template_name = data.get("template")
        resolve_file(source["root"], template_name)
        parameters_file = data.get("parametersFile")
        if parameters_file:
            resolve_file(source["root"], parameters_file)
        parameter = data.get("locationParameter", "location")
        if not isinstance(parameter, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", parameter):
            raise AppError("Enter the template's location parameter name.")
        alternatives = data.get("alternatives", [])
        if not isinstance(alternatives, list) or len(alternatives) > 2:
            raise AppError("Select at most two alternative regions.")
        regions = [data.get("region")] + alternatives
        if any(not isinstance(r, str) or not re.fullmatch(r"[a-z][a-z0-9]{0,62}", r) for r in regions):
            raise AppError("Select valid Azure region identifiers.")
        if len(set(regions)) != len(regions):
            raise AppError("Target and alternative regions must be different.")
        level = data.get("validationLevel", "Provider")
        if level not in {"Provider", "ProviderNoRbac"}:
            raise AppError("Choose Provider or ProviderNoRbac validation.")
        if not self.validation_lock.acquire(blocking=False):
            raise AppError("A validation is already running. Wait for it to finish.", 409)
        job_id = uuid4().hex
        with self.lock:
            self.jobs[job_id] = {
                "id": job_id, "status": "running", "results": [], "error": None,
            }
        threading.Thread(
            target=self._validate_worker,
            args=(job_id, source, template_name, parameters_file, subscription,
                  resource_group, regions, parameter, level),
            daemon=True,
        ).start()
        return job_id

    def _validate_worker(
        self, job_id, source, template_name, parameters_file,
        subscription, resource_group, regions, parameter, level,
    ):
        try:
            locations = self.list_locations(subscription)
            known_regions = {item["name"] for item in locations}
            if not set(regions).issubset(known_regions):
                raise AppError("One or more selected regions are not available in this subscription.")
            document = self.prepare_template(source, template_name)
            scope = deployment_scope(document)
            group_location = ""
            if scope == "resourceGroup":
                if not resource_group:
                    raise AppError("Select an existing resource group for this resource-group-scoped template.")
                group = self.cli.run(
                    ["group", "show", "--subscription", subscription, "--name", resource_group]
                )
                group_location = group.get("location", "")
            definition = document.get("parameters", {}).get(parameter)
            if not isinstance(definition, dict) or str(definition.get("type", "")).lower() != "string":
                raise AppError(
                    f"The template must declare a string parameter named '{parameter}'. "
                    "Choose the correct parameter or parameterize the resource locations."
                )
            params = self.prepare_parameters(source, parameters_file, document) if parameters_file else {}
            job_dir = self.workspace / job_id
            job_dir.mkdir()
            template_path = job_dir / "template.json"
            template_path.write_text(json.dumps(document), encoding="utf-8")
            for region in regions:
                candidate_params = copy.deepcopy(params)
                candidate_params[parameter] = {"value": region}
                params_path = job_dir / "parameters.json"
                params_path.write_text(
                    json.dumps({"parameters": candidate_params}), encoding="utf-8"
                )
                supplied = {k: v.get("value") for k, v in candidate_params.items()}
                location_warnings = check_locations(
                    document, supplied, region, group_location
                )
                warnings = list(location_warnings)
                warnings.append(PROVIDER_NOTE)
                if level == "ProviderNoRbac":
                    warnings.append("Deployment write permissions were not verified (ProviderNoRbac).")
                result = {
                    "region": region,
                    "status": "unknown",
                    "summary": "",
                    "checkedAt": "",
                    "details": None,
                    "coverage": {
                        "providerValidation": f"{level}: {PROVIDER_NOTE}",
                        "liveCapacity": CAPACITY_NOTE,
                    },
                    "warnings": warnings,
                }
                try:
                    scope_args = (
                        ["--resource-group", resource_group]
                        if scope == "resourceGroup" else ["--location", region]
                    )
                    response = self.cli.run(
                        [
                            "deployment", "group" if scope == "resourceGroup" else "sub", "validate",
                            "--subscription", subscription,
                            *scope_args,
                            "--name", f"region-preflight-{job_id[:12]}",
                            "--template-file", str(template_path),
                            "--parameters", "@" + str(params_path),
                            "--validation-level", level,
                            "--no-prompt", "true",
                        ],
                        timeout=300,
                    )
                    if not isinstance(response, dict):
                        raise CliError("Azure returned an unexpected validation response.")
                    error = response.get("error")
                    if error:
                        raise CliError(str(error.get("message", error)), error)
                    result["status"] = "unknown" if location_warnings else "passed"
                    result["summary"] = (
                        "Azure validation passed, but regional placement is not fully verified."
                        if location_warnings else
                        "Azure provider validation passed for the supplied configuration. "
                        "Deployment and live capacity are not guaranteed."
                    )
                    result["details"] = {
                        "subscription": subscription,
                        "resourceGroup": resource_group if scope == "resourceGroup" else None,
                        "deploymentScope": scope,
                        "locationParameter": parameter,
                        "validationLevel": level,
                        "providerValidation": "passed",
                    }
                except CliError as exc:
                    code = exc.details.get("code", "")
                    blocked = code in {
                        "InvalidTemplate", "InvalidTemplateDeployment", "InvalidParameter",
                        "InvalidParameterValue", "InvalidResourceLocation",
                        "LocationNotAvailableForResourceType", "SkuNotAvailable",
                        "QuotaExceeded", "OperationNotAllowed", "RequestDisallowedByPolicy",
                        "AuthorizationFailed", "MissingSubscriptionRegistration",
                        "ResourceGroupNotFound", "SubscriptionNotRegistered",
                    }
                    result["status"] = "blocked" if blocked else "unknown"
                    result["summary"] = (
                        "Azure rejected this configuration."
                        if blocked else "Validation could not establish a result."
                    )
                    result["details"] = exc.details
                result["checkedAt"] = datetime.now(timezone.utc).isoformat()
                with self.lock:
                    self.jobs[job_id]["results"].append(result)
            with self.lock:
                self.jobs[job_id]["status"] = "completed"
        except (AppError, OSError, ValueError, TypeError, KeyError) as exc:
            with self.lock:
                self.jobs[job_id].update(status="failed", error=str(exc))
        finally:
            self.validation_lock.release()

    def get_job(self, job_id: str) -> dict:
        with self.lock:
            if job_id not in self.jobs:
                raise AppError("Validation job not found.", 404)
            return copy.deepcopy(self.jobs[job_id])


def require_subscription(value) -> str:
    if not isinstance(value, str):
        raise AppError("Select an Azure subscription.")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise AppError("The subscription must be an Azure subscription UUID.") from exc


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            # Windows SO_REUSEADDR can let two app instances share one port.
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_handler(app: Application):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # Do not log request data, Azure output or file paths.
            pass

        def send_content(self, status: int, content: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'self'",
            )
            self.end_headers()
            self.wfile.write(content)

        def send_json(self, status: int, data):
            self.send_content(status, json.dumps(data).encode(), "application/json; charset=utf-8")

        def guard(self, api: bool):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != origin.removeprefix("http://"):
                raise AppError("Invalid host. Open the printed 127.0.0.1 application URL.", 403)
            request_origin = self.headers.get("Origin")
            if request_origin and request_origin != origin:
                raise AppError("Cross-origin requests are not allowed.", 403)
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                raise AppError("Cross-site requests are not allowed.", 403)
            if api and not secrets.compare_digest(
                self.headers.get("X-Session-Token", ""), app.token
            ):
                raise AppError("Invalid session token. Reload the local application.", 403)

        def do_GET(self):
            self.handle_request(False)

        def do_POST(self):
            self.handle_request(True)

        def handle_request(self, post: bool):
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
                    if length <= 0 or length > MAX_BODY:
                        raise AppError("Requests must contain JSON and be no larger than 12 MiB.", 413)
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

        def route_get(self, path: str, query: dict):
            if path == "/api/status":
                return self.send_json(200, app.cli.status())
            if path == "/api/subscriptions":
                return self.send_json(200, {"subscriptions": app.cli.run(["account", "list"])})
            if path in {"/api/resource-groups", "/api/locations"}:
                subscription = require_subscription(query.get("subscription", [None])[0])
                values = (
                    app.cli.run(["group", "list", "--subscription", subscription])
                    if path.endswith("resource-groups")
                    else app.list_locations(subscription)
                )
                key = "resourceGroups" if path.endswith("resource-groups") else "locations"
                return self.send_json(200, {key: values})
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

        def route_post(self, path: str, data: dict):
            if path == "/api/configuration-region":
                return self.send_json(200, app.configuration_region(data))
            if path == "/api/inspect":
                return self.send_json(200, app.inspect(data))
            if path == "/api/validate":
                return self.send_json(202, {"jobId": app.start_validation(data)})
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
    print("Local only. Press Ctrl+C to stop. No deployment commands are executed.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Azure Region Preflight.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
