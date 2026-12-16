import copy
import http.client
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("region_preflight_app", ROOT / "app.py")
app = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(app)

SUBSCRIPTION = "11111111-2222-3333-4444-555555555555"
REGIONS = ["eastus", "westus", "northeurope"]


def template(location="[parameters('location')]"):
    return {
        "parameters": {"location": {"type": "string", "defaultValue": "westus"}},
        "resources": [
            {"type": "Microsoft.Storage/storageAccounts", "name": "example", "location": location}
        ],
    }


def upload(path, document):
    return {"path": path, "content": json.dumps(document)}


class FakeCli:
    def __init__(self):
        self.calls = []
        self.validations = []
        self.responses = {}
        self.login_started = False

    def run(self, args, timeout=180, expect_json=True):
        self.calls.append(list(args))
        if args[:2] == ["account", "list-locations"]:
            return [{"name": region} for region in REGIONS]
        if args[:2] == ["group", "show"]:
            return {"name": "existing-group", "location": "eastus"}
        if args[:3] == ["deployment", "group", "validate"]:
            params_path = Path(args[args.index("--parameters") + 1][1:])
            params = json.loads(params_path.read_text(encoding="utf-8"))
            region = params["parameters"]["location"]["value"]
            self.validations.append(
                {"args": list(args), "parameters": params, "timeout": timeout}
            )
            response = self.responses.get(region, {})
            if isinstance(response, Exception):
                raise response
            return copy.deepcopy(response)
        if args == ["account", "list"]:
            return [{"id": SUBSCRIPTION, "name": "Example subscription"}]
        raise AssertionError(f"Unexpected CLI command: {args}")

    def status(self):
        return {"cliAvailable": True, "signedIn": True}

    def start_login(self):
        self.login_started = True

    def logout(self):
        pass

    def close(self):
        pass


class ExistingCliSessionTests(unittest.TestCase):
    def test_existing_profile_is_inherited_and_only_accounts_are_read(self):
        account = {"id": SUBSCRIPTION, "name": "Existing account", "isDefault": True}
        with patch.dict(os.environ, {"AZURE_CONFIG_DIR": str(ROOT / "custom-azure-profile")}):
            with patch.object(app, "cli_command", return_value=["az"]):
                cli = app.AzureCli()
        with patch.object(app.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps([account])
            status = cli.status()
        self.assertEqual(cli.env["AZURE_CONFIG_DIR"], str(ROOT / "custom-azure-profile"))
        self.assertTrue(status["signedIn"])
        self.assertEqual(status["account"]["id"], SUBSCRIPTION)
        self.assertEqual(run.call_args.args[0], [
            "az", "account", "list", "--only-show-errors", "--output", "json",
        ])

    def test_default_profile_is_not_replaced_when_config_directory_is_unset(self):
        environment = {key: value for key, value in os.environ.items() if key != "AZURE_CONFIG_DIR"}
        with patch.dict(os.environ, environment, clear=True):
            cli = app.AzureCli()
        self.assertNotIn("AZURE_CONFIG_DIR", cli.env)
        with patch.object(cli, "run", return_value=[]):
            self.assertFalse(cli.status()["signedIn"])


class ApplicationFixture(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory
        self.temp_patch = patch.object(
            app.tempfile,
            "TemporaryDirectory",
            side_effect=lambda **kwargs: temporary_directory(dir=ROOT, **kwargs),
        )
        self.temp_patch.start()
        self.addCleanup(self.temp_patch.stop)
        self.cli = FakeCli()
        self.application = app.Application(self.cli)
        self.addCleanup(self.application.close)

    def inspect_template(self, document=None, parameters=None):
        files = [upload("main.json", document if document is not None else template())]
        if parameters is not None:
            files.append(
                upload(
                    "main.parameters.json",
                    {
                        "$schema": "https://schema.management.azure.com/schemas/"
                        "2019-04-01/deploymentParameters.json#",
                        "parameters": parameters,
                    },
                )
            )
        return self.application.inspect({"files": files})

    def validate(self, source, **overrides):
        data = {
            "subscription": SUBSCRIPTION,
            "resourceGroup": "existing-group",
            "sourceId": source["sourceId"],
            "template": "main.json",
            "region": "eastus",
            "locationParameter": "location",
        }
        data.update(overrides)
        finished = threading.Event()
        worker = self.application._validate_worker

        def complete(*args):
            try:
                worker(*args)
            finally:
                finished.set()

        with patch.object(self.application, "_validate_worker", side_effect=complete):
            job_id = self.application.start_validation(data)
            self.assertTrue(finished.wait(5), "Validation worker did not finish within five seconds")
        return self.application.get_job(job_id)


class ApplicationTests(ApplicationFixture):
    def test_inspect_uploaded_arm_template_and_parameter_file(self):
        result = self.inspect_template(parameters={"location": {"value": "westus"}})
        self.assertEqual(result["templates"], ["main.json"])
        self.assertEqual(result["parameterFiles"], ["main.parameters.json"])
        self.assertEqual(result["warnings"], [])
        self.assertTrue(self.application.sources[result["sourceId"]]["uploaded"])

    def test_inspect_local_file_and_sibling_parameters(self):
        root = self.application.workspace / "local"
        root.mkdir()
        (root / "main.json").write_text(json.dumps(template()), encoding="utf-8")
        (root / "prod.parameters.json").write_text(
            json.dumps(
                {
                    "$schema": "https://schema.management.azure.com/schemas/"
                    "2019-04-01/deploymentParameters.json#",
                    "parameters": {"location": {"value": "eastus"}},
                }
            ),
            encoding="utf-8",
        )
        result = self.application.inspect({"path": str(root / "main.json")})
        self.assertEqual(result["templates"], ["main.json"])
        self.assertEqual(result["parameterFiles"], ["prod.parameters.json"])
        self.assertFalse(self.application.sources[result["sourceId"]]["uploaded"])

    def test_upload_rejects_traversal_and_absolute_paths(self):
        for path in (
            "../escape.json",
            r"..\escape.json",
            "/absolute.json",
            r"C:\outside\main.json",
            "C:/outside/main.json",
            r"\\server\share\main.json",
            "C:main.json",
        ):
            with self.subTest(path=path), self.assertRaises(app.AppError):
                self.application.inspect({"files": [upload(path, template())]})
        self.assertEqual(self.application.sources, {})

    def test_upload_rejects_duplicate_normalized_paths(self):
        for duplicate in ("main.json", "MAIN.JSON", r"folder\main.json"):
            first = "folder/main.json" if duplicate.startswith("folder") else "main.json"
            with self.subTest(duplicate=duplicate), self.assertRaisesRegex(
                app.AppError, "Duplicate"
            ):
                self.application.inspect(
                    {"files": [upload(first, template()), upload(duplicate, template())]}
                )

    def test_each_region_uses_exact_override_and_explicit_scope(self):
        original_params = {
            "location": {"value": "westus"},
            "storageName": {"value": "unchanged"},
            "secret": {"reference": {"keyVault": {"id": "/vault"}, "secretName": "secret"}},
        }
        source = self.inspect_template(parameters=original_params)
        job = self.validate(
            source,
            parametersFile="main.parameters.json",
            alternatives=["westus", "northeurope"],
            validationLevel="ProviderNoRbac",
        )
        self.assertEqual(job["status"], "completed")
        self.assertEqual([r["status"] for r in job["results"]], ["passed"] * 3)
        self.assertEqual(len(self.cli.validations), 3)
        for region, validation in zip(REGIONS, self.cli.validations):
            with self.subTest(region=region):
                args = validation["args"]
                self.assertEqual(args[:3], ["deployment", "group", "validate"])
                self.assertEqual(args[args.index("--subscription") + 1], SUBSCRIPTION)
                self.assertEqual(args[args.index("--resource-group") + 1], "existing-group")
                self.assertEqual(args[args.index("--validation-level") + 1], "ProviderNoRbac")
                self.assertEqual(validation["parameters"]["parameters"]["location"], {"value": region})
                self.assertEqual(
                    validation["parameters"]["parameters"]["storageName"], {"value": "unchanged"}
                )
                self.assertEqual(
                    validation["parameters"]["parameters"]["secret"], original_params["secret"]
                )
        for args in self.cli.calls:
            self.assertIn("--subscription", args)
            self.assertEqual(args[args.index("--subscription") + 1], SUBSCRIPTION)
        stored = app.read_json(
            self.application.sources[source["sourceId"]]["root"] / "main.parameters.json"
        )
        self.assertEqual(stored["parameters"], original_params)
        self.assertTrue(
            all(
                any("permissions were not verified" in warning for warning in result["warnings"])
                for result in job["results"]
            )
        )

    def test_default_validation_level_is_provider(self):
        job = self.validate(self.inspect_template())
        self.assertEqual(job["results"][0]["status"], "passed")
        args = self.cli.validations[0]["args"]
        self.assertEqual(args[args.index("--validation-level") + 1], "Provider")

    def test_known_azure_rejections_are_blocked(self):
        for code in ("SkuNotAvailable", "QuotaExceeded", "RequestDisallowedByPolicy"):
            with self.subTest(code=code):
                self.cli.responses["eastus"] = app.CliError(
                    "Azure rejected the request", {"code": code, "message": "Rejected"}
                )
                job = self.validate(self.inspect_template())
                self.assertEqual(job["status"], "completed")
                self.assertEqual(job["results"][0]["status"], "blocked")
                self.assertEqual(job["results"][0]["details"]["code"], code)

    def test_transport_failure_is_unknown_and_other_regions_continue(self):
        self.cli.responses["eastus"] = app.CliError(
            "Connection failed", {"code": "ConnectionError", "message": "Connection failed"}
        )
        job = self.validate(self.inspect_template(), alternatives=["westus"])
        self.assertEqual(job["status"], "completed")
        self.assertEqual([r["status"] for r in job["results"]], ["unknown", "passed"])

    def test_azure_error_response_is_not_a_pass(self):
        self.cli.responses["eastus"] = {
            "error": {"code": "InvalidTemplateDeployment", "message": "Invalid deployment"}
        }
        job = self.validate(self.inspect_template())
        self.assertEqual(job["results"][0]["status"], "blocked")

    def test_hardcoded_or_unresolved_locations_remain_unverified(self):
        for location in ("westus", "[concat('east', 'us')]"):
            with self.subTest(location=location):
                job = self.validate(self.inspect_template(template(location)))
                result = job["results"][0]
                self.assertEqual(job["status"], "completed")
                self.assertEqual(result["status"], "unknown")
                self.assertEqual(result["details"]["providerValidation"], "passed")
                self.assertTrue(any("example:" in warning for warning in result["warnings"]))

    def test_missing_location_parameter_fails_without_deployment(self):
        document = template()
        del document["parameters"]["location"]
        job = self.validate(self.inspect_template(document))
        self.assertEqual(job["status"], "failed")
        self.assertIn("string parameter named 'location'", job["error"])
        self.assertEqual(job["results"], [])
        self.assertEqual(self.cli.validations, [])


class LocationTests(unittest.TestCase):
    def test_parameters_defaults_and_variable_indirection(self):
        document = template("[variables('resourceLocation')]")
        document["variables"] = {"resourceLocation": "[parameters('location')]"}
        document["parameters"]["location"]["defaultValue"] = "eastus"
        self.assertEqual(app.check_locations(document, {}, "eastus", "westus"), [])
        self.assertEqual(
            app.check_locations(document, {"location": "westus"}, "westus", "eastus"), []
        )
        self.assertTrue(app.check_locations(document, {}, "westus", "westus"))

    def test_nested_inline_deployment_receives_parent_parameter_mapping(self):
        document = template()
        child = template("[variables('resourceLocation')]")
        child["parameters"] = {"childRegion": {"type": "string", "defaultValue": "westus"}}
        child["variables"] = {"resourceLocation": "[parameters('childRegion')]"}
        document["resources"] = [
            {
                "type": "Microsoft.Resources/deployments",
                "name": "nested",
                "properties": {
                    "expressionEvaluationOptions": {"scope": "inner"},
                    "parameters": {"childRegion": {"value": "[parameters('location')]"}},
                    "template": child,
                },
            }
        ]
        self.assertEqual(
            app.check_locations(document, {"location": "eastus"}, "eastus", "westus"), []
        )
        document["resources"][0]["properties"]["parameters"]["childRegion"]["value"] = "westus"
        warnings = app.check_locations(document, {"location": "eastus"}, "eastus", "westus")
        self.assertEqual(len(warnings), 1)
        self.assertIn("nested/example", warnings[0])

    def test_nested_template_without_inner_scope_is_not_certified(self):
        document = template()
        document["resources"] = [{
            "type": "Microsoft.Resources/deployments",
            "name": "nested",
            "properties": {
                "parameters": {"location": {"value": "[parameters('location')]"}},
                "template": template(),
            },
        }]
        warnings = app.check_locations(document, {"location": "eastus"}, "eastus", "westus")
        self.assertTrue(any("evaluation scope is not certified" in item for item in warnings))

    def test_invalid_nested_parameters_are_reported_instead_of_crashing(self):
        document = template()
        document["resources"] = [{
            "type": "Microsoft.Resources/deployments",
            "name": "nested",
            "properties": {
                "expressionEvaluationOptions": {"scope": "inner"},
                "template": {"parameters": [], "resources": []},
            },
        }]
        warnings = app.check_locations(document, {"location": "eastus"}, "eastus", "westus")
        self.assertTrue(any("unsupported parameter definitions" in item for item in warnings))

    def test_unresolved_variable_cycles_are_unverified(self):
        document = template("[variables('cycle')]")
        document["variables"] = {"cycle": "[variables('cycle')]"}
        warnings = app.check_locations(document, {}, "eastus", "eastus")
        self.assertEqual(len(warnings), 1)
        self.assertIn("could not be resolved", warnings[0])

    def test_global_location_is_allowed(self):
        self.assertEqual(app.check_locations(template("global"), {}, "eastus", "westus"), [])


class HttpGuardTests(ApplicationFixture):
    def setUp(self):
        super().setUp()
        self.server = app.LocalServer(
            ("127.0.0.1", 0), app.make_handler(self.application)
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def request(self, headers=None, method="GET", path="/api/status", body=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=5
        )
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_api_requires_matching_session_token(self):
        for token in (None, "incorrect"):
            headers = {} if token is None else {"X-Session-Token": token}
            with self.subTest(token=token):
                status, _ = self.request(headers)
                self.assertEqual(status, 403)
        status, response = self.request({"X-Session-Token": self.application.token})
        self.assertEqual(status, 200)
        self.assertTrue(response["signedIn"])

    def test_second_server_cannot_share_the_same_port(self):
        with self.assertRaises(OSError):
            app.LocalServer(
                ("127.0.0.1", self.server.server_port),
                app.make_handler(self.application),
            )

    def test_web_cannot_start_login_or_log_out_the_shared_profile(self):
        for path in ("/api/login", "/api/logout"):
            with self.subTest(path=path):
                status, _ = self.request(
                    headers={
                        "X-Session-Token": self.application.token,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                    path=path,
                    body="{}",
                )
                self.assertEqual(status, 404)
        self.assertFalse(self.cli.login_started)
        self.assertEqual(self.cli.calls, [])

    def test_http_upload_and_three_region_validation(self):
        headers = {
            "X-Session-Token": self.application.token,
            "Content-Type": "application/json",
        }
        status, source = self.request(
            headers=headers, method="POST", path="/api/inspect",
            body=json.dumps({"files": [upload("main.json", template())]}),
        )
        self.assertEqual(status, 200)
        status, started = self.request(
            headers=headers, method="POST", path="/api/validate",
            body=json.dumps({
                "sourceId": source["sourceId"], "template": "main.json",
                "subscription": SUBSCRIPTION, "resourceGroup": "existing-group",
                "region": REGIONS[0], "alternatives": REGIONS[1:],
            }),
        )
        self.assertEqual(status, 202)
        deadline = time.monotonic() + 5
        while True:
            status, job = self.request(headers=headers, path=f"/api/jobs/{started['jobId']}")
            self.assertEqual(status, 200)
            if job["status"] != "running" or time.monotonic() >= deadline:
                break
            threading.Event().wait(0.01)
        self.assertEqual(job["status"], "completed")
        self.assertEqual([item["region"] for item in job["results"]], REGIONS)
        self.assertEqual([item["status"] for item in job["results"]], ["passed"] * 3)

    def test_host_origin_and_fetch_site_guards(self):
        valid = {"X-Session-Token": self.application.token}
        for invalid in (
            {"Host": f"localhost:{self.server.server_port}"},
            {"Host": "attacker.example"},
            {"Origin": "https://attacker.example"},
            {"Origin": "null"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            with self.subTest(headers=invalid):
                status, _ = self.request(valid | invalid)
                self.assertEqual(status, 403)
        origin = f"http://127.0.0.1:{self.server.server_port}"
        status, _ = self.request(valid | {"Origin": origin, "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200)

    def test_rejected_post_does_not_start_login(self):
        status, _ = self.request(
            {"Content-Type": "application/json"},
            method="POST",
            path="/api/login",
            body="{}",
        )
        self.assertEqual(status, 403)
        self.assertFalse(self.cli.login_started)


if __name__ == "__main__":
    unittest.main()
