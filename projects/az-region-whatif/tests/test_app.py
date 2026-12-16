import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from catalogue import Catalogue
from inventory import Inventory
from quota import Quotas

SUBSCRIPTION = "11111111-2222-3333-4444-555555555555"


class Fixture(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path


class InventoryTests(Fixture):
    def test_extracts_only_availability_fields_with_missing_unrelated_parameters(self):
        self.write("main.bicep", """
param location string = 'eastus'
param tenantId string
param sshPublicKey string
resource vm 'Microsoft.Compute/virtualMachines@2024-01-01' = {
  location: location
  properties: {
    hardwareProfile: { vmSize: 'Standard_D2as_v5' }
    osProfile: { adminUsername: missingParameter, customData: loadTextContent('missing.txt') }
  }
}
""")
        self.write("dev.bicepparam", """
using './main.bicep'
param tenantId = readEnvironmentVariable('DO_NOT_READ_THIS')
param unrelated = invalidFunction()
param location = 'westus'
""")
        with patch.dict(os.environ, {"DO_NOT_READ_THIS": "must-not-appear"}):
            with patch.object(app.subprocess, "run", side_effect=AssertionError("No compiler")):
                result = Inventory(self.root).read("main.bicep", "dev.bicepparam")
        self.assertEqual(result["region"], "westus")
        self.assertEqual(result["regionSource"], "parameterFile")
        self.assertEqual(result["services"][0]["size"], "Standard_D2as_v5")
        self.assertEqual(result["services"][0]["location"], "westus")
        self.assertNotIn("must-not-appear", json.dumps(result))
        self.assertEqual(result["warnings"], [])

    def test_local_modules_and_pool_loops_retain_both_compute_sizes(self):
        self.write("main.bicep", """
param location string = 'swedencentral'
module aks './aks.bicep' = { name: 'aks', params: { location: location, tenantId: missing } }
""")
        self.write("aks.bicep", """
param location string
param tenantId string
resource aks 'Microsoft.ContainerService/managedClusters@2024-01-01' = {
 location: location
 sku: { name: 'Base', tier: 'Standard' }
 properties: {
  agentPoolProfiles: [for pool in [
   { name: 'sys', size: 'Standard_D4as_v5' }
   { name: 'usr', size: 'Standard_D2as_v5' }
  ]: { name: pool.name, vmSize: pool.size, count: missing }]
 }
}
""")
        result = Inventory(self.root).read("main.bicep")
        self.assertEqual({row["size"] for row in result["services"]}, {"Standard_D4as_v5", "Standard_D2as_v5"})
        self.assertTrue(all(row["location"] == "swedencentral" for row in result["services"]))
        self.assertTrue(all(row["skuTier"] == "Standard" for row in result["services"]))

    def test_external_avm_inputs_without_restoring_or_expanding_module(self):
        self.write("main.bicep", """
module registry 'br/public:avm/res/container-registry/registry:0.13.1' = {
 name: 'registry'
 params: { location: 'eastus', acrSku: 'Premium', tenantId: missing }
}
""")
        result = Inventory(self.root).read("main.bicep")
        row = result["services"][0]
        self.assertEqual((row["service"], row["sku"]), ("Microsoft.ContainerRegistry/registries", "Premium"))
        self.assertIn("not expanded", row["notes"][0])

    def test_local_module_paths_without_dot_prefix_are_expanded(self):
        self.write("main.bicep", """
param location string = 'eastus2'
module network 'modules/network.bicep' = { name: 'network', params: { location: location } }
module vm 'modules/vm.bicep' = { name: 'vm', params: { location: location } }
""")
        self.write("modules/network.bicep", """
param location string
resource vnet 'Microsoft.Network/virtualNetworks@2024-01-01' = { location: location }
""")
        self.write("modules/vm.bicep", """
param location string
resource vm 'Microsoft.Compute/virtualMachines@2024-01-01' = {
 location: location
 properties: { hardwareProfile: { vmSize: 'Standard_D2as_v5' } }
}
""")
        result = Inventory(self.root).read("main.bicep")
        self.assertEqual({item["service"] for item in result["services"]}, {
            "Microsoft.Network/virtualNetworks", "Microsoft.Compute/virtualMachines",
        })
        self.assertTrue(all(item["location"] == "eastus2" for item in result["services"]))
        self.assertEqual(result["warnings"], [])

    def test_unknown_relevant_values_do_not_hide_known_services(self):
        self.write("main.bicep", """
param location string
param requestedSku string
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
 location: location
 sku: { name: requestedSku }
}
""")
        result = Inventory(self.root).read("main.bicep")
        self.assertIsNone(result["region"])
        self.assertEqual(len(result["services"]), 1)
        self.assertIsNone(result["services"][0]["sku"])
        self.assertTrue(any("SKU" in note for note in result["services"][0]["notes"]))

    def test_arm_values_resolve_without_checking_other_required_parameters(self):
        self.write("main.json", json.dumps({
            "parameters": {
                "location": {"defaultValue": "eastus"},
                "requiredSecret": {"type": "securestring"},
                "sku": {"defaultValue": "Standard_LRS"},
            },
            "resources": [{
                "type": "Microsoft.Storage/storageAccounts",
                "location": "[parameters('location')]",
                "sku": {"name": "[parameters('sku')]"},
                "properties": {"invalidDeploymentField": "[parameters('requiredSecret')]"},
            }],
        }))
        self.write("dev.json", json.dumps({"parameters": {"location": {"value": "westus"}, "invalid": 5}}))
        result = Inventory(self.root).read("main.json", "dev.json")
        self.assertEqual(result["region"], "westus")
        self.assertEqual(result["services"][0]["sku"], "Standard_LRS")

    def test_existing_references_comments_and_strings_are_not_new_services(self):
        self.write("main.bicep", """
// resource notReal 'Microsoft.Compute/virtualMachines@x' = {}
var text = 'resource fake'
resource existingCluster 'Microsoft.ContainerService/managedClusters@x' existing = { name: 'a' }
resource storage 'Microsoft.Storage/storageAccounts@x' = { location: 'eastus' }
""")
        result = Inventory(self.root).read("main.bicep")
        self.assertEqual([row["service"] for row in result["services"]], ["Microsoft.Storage/storageAccounts"])

    def test_unavailable_module_is_explicit_and_never_read_outside_source(self):
        self.write("main.bicep", "module external '../outside.bicep' = { name: 'outside' }\n")
        result = Inventory(self.root).read("main.bicep")
        self.assertEqual(result["services"], [])
        self.assertTrue(any("outside" in warning for warning in result["warnings"]))

    def test_inheritance_and_no_region_override_keeps_template_default(self):
        self.write("main.bicep", "param location string = 'eastus'\n")
        self.write("base.bicepparam", "using './main.bicep'\nparam location = 'westus'\n")
        self.write("dev.bicepparam", "using './main.bicep'\nextends './base.bicepparam'\nparam unrelated = missing\n")
        result = Inventory(self.root).read("main.bicep", "dev.bicepparam")
        self.assertEqual(result["region"], "westus")
        self.write("dev.bicepparam", "using './main.bicep'\nparam unrelated = readEnvironmentVariable('MISSING')\n")
        self.assertEqual(Inventory(self.root).read("main.bicep", "dev.bicepparam")["region"], "eastus")

    def test_unresolved_size_container_does_not_appear_fully_checked(self):
        self.write("main.bicep", """
param machineProfile object
resource vm 'Microsoft.Compute/virtualMachines@x' = {
 location: 'eastus'
 properties: machineProfile
}
""")
        item = Inventory(self.root).read("main.bicep")["services"][0]
        self.assertIsNone(item["size"])
        self.assertTrue(any("size" in note for note in item["notes"]))

    def test_unrelated_wrong_arm_parameter_shapes_do_not_block_known_fields(self):
        self.write("main.json", json.dumps({
            "parameters": ["wrong-but-unrelated"],
            "variables": 7,
            "resources": [{
                "type": "Microsoft.Storage/storageAccounts", "location": "eastus",
                "sku": {"name": "Standard_LRS"},
            }],
        }))
        result = Inventory(self.root).read("main.json")
        self.assertEqual(result["services"][0]["sku"], "Standard_LRS")

    def test_arm_variable_property_resolves_parameter_expression(self):
        self.write("main.json", json.dumps({
            "parameters": {"storageSku": {"defaultValue": "Standard_LRS"}},
            "variables": {"settings": {"sku": "[parameters('storageSku')]"}},
            "resources": [{
                "type": "Microsoft.Storage/storageAccounts", "location": "eastus",
                "sku": {"name": "[variables('settings').sku]"},
            }],
        }))
        result = Inventory(self.root).read("main.json")
        self.assertEqual(result["services"][0]["sku"], "Standard_LRS")

    def test_discovers_unlisted_resource_types_and_kind_without_service_configuration(self):
        self.write("main.bicep", """
param requestedSku string = 'Small'
resource widget 'Contoso.Example/widgets@2024-01-01' = {
 location: 'eastus'
 kind: 'Regional'
 sku: { name: requestedSku }
}
""")
        item = Inventory(self.root).read("main.bicep")["services"][0]
        self.assertEqual((item["service"], item["sku"], item["kind"]), ("Contoso.Example/widgets", "Small", "Regional"))
        self.assertEqual(item["notes"], [])

    def test_appservice_worker_platform_is_extracted_without_additional_inputs(self):
        self.write("main.bicep", """
param unknownPlatform bool
param unknownProperties object
resource linux 'Microsoft.Web/serverfarms@2023-12-01' = {
 kind: 'linux'
 sku: { name: 'B1', tier: 'Basic' }
 properties: { reserved: true }
}
resource windows 'Microsoft.Web/serverfarms@2023-12-01' = { sku: { name: 'B1' } }
resource container 'Microsoft.Web/serverfarms@2023-12-01' = {
 sku: { name: 'P1v3' }
 properties: { hyperV: true }
}
resource unresolved 'Microsoft.Web/serverfarms@2023-12-01' = {
 sku: { name: 'B1' }
 properties: { reserved: unknownPlatform }
}
resource unresolvedProperties 'Microsoft.Web/serverfarms@2023-12-01' = {
 sku: { name: 'B1' }
 properties: unknownProperties
}
module external 'br/public:avm/res/web/serverfarm:0.1.0' = {
 name: 'external'
 params: { skuName: 'B1' }
}
""")
        items = Inventory(self.root).read("main.bicep")["services"]
        self.assertEqual([item["platform"] for item in items], ["linux", "windows", "windows-container", None, None, None])
        self.write("main.json", json.dumps({
            "parameters": {"linux": {"defaultValue": True}},
            "resources": [{
                "type": "Microsoft.Web/serverfarms", "sku": {"name": "B1"},
                "properties": {"reserved": "[parameters('linux')]"},
            }],
        }))
        self.assertEqual(Inventory(self.root).read("main.json")["services"][0]["platform"], "linux")
        self.assertFalse(Inventory(self.root).read("main.json")["services"][0]["zoneRedundant"])

    def test_appservice_quota_zone_hint_is_resolved_without_other_parameter_validation(self):
        self.write("main.bicep", """
param unknownZone bool
resource zonal 'Microsoft.Web/serverfarms@2023-12-01' = {
 sku: { name: 'P1v3' }
 properties: { zoneRedundant: true }
}
resource unknown 'Microsoft.Web/serverfarms@2023-12-01' = {
 sku: { name: 'P1v3' }
 properties: { zoneRedundant: unknownZone }
}
""")
        items = Inventory(self.root).read("main.bicep")["services"]
        self.assertEqual([item["zoneRedundant"] for item in items], [True, None])


class FakeCli:
    def __init__(self):
        self.calls = []
        self.compute = [{"name": "Standard_D2as_v5", "family": "standardDASv5Family", "restrictions": []}]
        self.failure = None
        self.provider_locations = ["East US"]
        self.cloud = "AzureCloud"
        self.providers = {
            "Microsoft.Compute": ["virtualMachines"],
            "Microsoft.Storage": ["storageAccounts"],
            "Microsoft.ContainerService": ["managedClusters"],
            "Microsoft.OperationalInsights": ["workspaces"],
            "Microsoft.Network": ["publicIPAddresses", "bastionHosts"],
            "Microsoft.Web": ["serverfarms"],
        }
        self.provider_versions = ["2023-05-01"]
        self.provider_skus = {
            "Microsoft.Storage": {"value": [{
                "name": "Standard_LRS", "resourceType": "storageAccounts",
                "locations": ["eastus"], "kind": "StorageV2",
            }]},
        }
        self.pages = {}
        self.appservice_locations = [{"name": "East US"}]
        self.usages = {
            "Microsoft.Compute": {"value": [
                {"name": {"value": "cores", "localizedValue": "Total Regional vCPUs"}, "currentValue": "0", "limit": "100", "unit": "Count"},
                {"name": {"value": "virtualMachines"}, "currentValue": 0, "limit": 25000, "unit": "Count"},
                {"name": {"value": "standardDASv5Family"}, "currentValue": 0, "limit": 100, "unit": "Count"},
            ]},
            "Microsoft.Web": {"value": [
                {"name": {"value": "B1", "localizedValue": "B1 VMs"}, "currentValue": 3, "limit": 10, "unit": "Instances"},
                {"name": {"value": "F1"}, "currentValue": 10, "limit": 10, "unit": "Instances"},
                {"name": {"value": "P1v3"}, "currentValue": 10, "limit": 10, "unit": "Instances"},
                {"name": {"value": "P1v3_AZ"}, "currentValue": 6, "limit": 10, "unit": "Instances"},
            ]},
        }

    def run(self, args):
        self.calls.append(args)
        if args == ["account", "list"]:
            return [{"id": SUBSCRIPTION, "isDefault": True}]
        if args[:2] == ["account", "show"]:
            return {"environmentName": self.cloud}
        if args[:2] == ["provider", "show"]:
            if self.failure:
                raise self.failure
            namespace = args[args.index("--namespace") + 1]
            return {"resourceTypes": [
                {"resourceType": kind, "locations": self.provider_locations, "apiVersions": self.provider_versions}
                for kind in self.providers.get(namespace, ["unknown"])
            ]}
        if args[:2] == ["vm", "list-skus"]:
            return self.compute
        if args[:2] == ["appservice", "list-locations"]:
            if isinstance(self.appservice_locations, Exception):
                raise self.appservice_locations
            return self.appservice_locations
        if args[:3] == ["rest", "--method", "get"]:
            url = args[args.index("--url") + 1]
            if url in self.pages:
                return self.pages[url]
            if "/locations?" in url:
                return {"value": [{"name": "eastus"}, {"name": "westus"}]}
            if "/usages?" in url:
                namespace = url.split("/providers/")[1].split("/")[0]
                response = self.usages.get(namespace, app.CliError("No regional quota endpoint"))
                if isinstance(response, Exception):
                    raise response
                return response
            if "/skus?" in url:
                namespace = url.split("/providers/")[1].split("/")[0]
                if namespace not in self.provider_skus:
                    raise app.CliError("No SKU catalogue at the discovered endpoint")
                response = self.provider_skus[namespace]
                if isinstance(response, Exception):
                    raise response
                return response
        raise AssertionError(f"Unexpected command (no compilation/deployment calls allowed): {args}")

    def status(self):
        return {"cliAvailable": True, "signedIn": True}


def row(**overrides):
    return {
        "service": "Microsoft.Compute/virtualMachines", "size": "Standard_D2as_v5",
        "sku": None, "skuTier": None, "location": "eastus", "notes": [],
        "source": "main.bicep:vm", **overrides,
    }


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.cli = FakeCli()
        self.catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)

    def test_catalog_support_and_explicit_subscription_without_parameter_validation(self):
        result = self.catalogue.assess(row(), "eastus")
        self.assertEqual(result["status"], "passed")
        self.assertTrue(all("--subscription" in args for args in self.cli.calls))
        self.assertTrue(all(args[args.index("--subscription") + 1] == SUBSCRIPTION for args in self.cli.calls))

    def test_missing_service_region_and_exact_compute_size_are_blocked(self):
        self.assertEqual(self.catalogue.assess(row(), "westus")["status"], "blocked")
        self.cli.compute = [{"name": "Standard_D2as_v50", "restrictions": []}]
        self.assertEqual(self.catalogue.assess(row(size="Standard_D2as_v5"), "eastus")["status"], "blocked")

    def test_location_restrictions_block_but_zone_restrictions_have_regional_support_with_remarks(self):
        for kind, expected in (("Location", "blocked"), ("Zone", "passed")):
            with self.subTest(kind=kind):
                self.cli.compute = [{
                    "name": "Standard_D2as_v5",
                    "restrictions": [{"type": kind, "reasonCode": "NotAvailableForSubscription",
                                      "restrictionInfo": {"locations": ["eastus"], "zones": ["2", "3"]}}],
                }]
                catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
                result = catalogue.assess(row(), "eastus")
                self.assertEqual(result["status"], expected)
                if kind == "Zone":
                    self.assertEqual(result["checks"][-1]["zonalRestrictions"], [{
                        "region": "eastus", "zones": ["2", "3"], "reasonCode": "NotAvailableForSubscription",
                    }])

    def test_missing_catalog_data_and_unsupported_sku_checks_are_unknown(self):
        result = self.catalogue.assess(row(service="Microsoft.ContainerService/managedClusters", sku="Base"), "eastus")
        self.assertEqual(result["status"], "unknown")
        self.assertTrue(any(check["kind"] == "size" and check["status"] == "passed" for check in result["checks"]))

    def test_storage_sku_is_checked_instead_of_using_service_presence_only(self):
        storage = row(service="Microsoft.Storage/storageAccounts", size=None, sku="Standard_LRS")
        self.assertEqual(self.catalogue.assess(storage, "eastus")["status"], "passed")
        self.assertEqual(self.catalogue.assess({**storage, "sku": "Premium_LRS"}, "eastus")["status"], "blocked")

    def test_new_provider_uses_automatic_sku_discovery_and_exact_resource_type(self):
        self.cli.providers["Contoso.Example"] = ["widgets", "gadgets", "skus"]
        self.cli.provider_versions = ["2025-01-01-preview", "2024-01-01", "2023-01-01"]
        self.cli.provider_skus["Contoso.Example"] = {"value": [
            {"name": "Small", "resourceType": "widgets", "locations": ["East US"]},
            {"name": "Small", "resourceType": "gadgets", "locations": ["West US"]},
        ]}
        item = row(service="Contoso.Example/widgets", sku="Small", size=None)
        self.assertEqual(self.catalogue.assess(item, "eastus")["status"], "passed")
        self.assertEqual(self.catalogue.sku(item["service"], "Small", "westus")["status"], "blocked")
        self.assertEqual(self.catalogue.sku("Contoso.Example/gadgets", "Small", "eastus")["status"], "blocked")
        requests = [args for args in self.cli.calls if args[0] == "rest"]
        self.assertEqual(len(requests), 1)
        self.assertIn("api-version=2024-01-01", requests[0][requests[0].index("--url") + 1])
        self.assertTrue(all(args[-2:] == ["--subscription", SUBSCRIPTION] for args in self.cli.calls))

    def test_discovered_sku_catalogue_respects_kind_and_reports_zonal_restrictions(self):
        entries = [
            {"name": "Standard_LRS", "resourceType": "storageAccounts", "kind": "StorageV2", "locations": ["westus"]},
            {"name": "Standard_LRS", "resourceType": "storageAccounts", "kind": "BlobStorage", "locations": ["eastus"]},
        ]
        self.cli.provider_skus["Microsoft.Storage"] = {"value": entries}
        self.assertEqual(self.catalogue.sku("Microsoft.Storage/storageAccounts", "Standard_LRS", "eastus", resource_kind="StorageV2")["status"], "blocked")
        entries[0]["restrictions"] = [{"type": "Zone", "values": ["1"]}]
        result = self.catalogue.sku("Microsoft.Storage/storageAccounts", "Standard_LRS", "westus", resource_kind="StorageV2")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["zonalRestrictions"][0]["zones"], ["1"])

    def test_zonal_remarks_work_for_new_providers_without_overriding_regional_or_unknown_restrictions(self):
        self.cli.providers["Contoso.Example"] = ["widgets"]
        zone = {"type": "Zone", "reasonCode": "NotAvailableForSubscription",
                "restrictionInfo": {"locations": ["eastus"], "zones": ["2"]}}
        for restrictions, expected, zonal in (
            ([zone], "passed", True),
            ([zone, {"type": "Location", "values": ["eastus"]}], "blocked", True),
            ([zone, {"type": "Location", "values": ["global"]}], "blocked", True),
            ([zone, {"type": "Unsupported"}], "unknown", True),
            ([{**zone, "restrictionInfo": {"locations": ["westus"], "zones": ["2"]}}], "passed", False),
            ([{"type": "Zone", "values": ["westus"]}], "passed", False),
            ([{"type": "Zone", "values": ["eastus"]}], "passed", True),
            ([{"type": "Location", "values": [""]}], "unknown", False),
            ([{"type": "Zone", "restrictionInfo": None}], "unknown", False),
        ):
            with self.subTest(restrictions=restrictions):
                self.cli.provider_skus["Contoso.Example"] = {"value": [{
                    "name": "Small", "resourceType": "widgets", "locations": ["eastus"],
                    "restrictions": restrictions,
                }]}
                catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
                result = catalogue.sku("Contoso.Example/widgets", "Small", "eastus")
                self.assertEqual(result["status"], expected)
                self.assertEqual(bool(result.get("zonalRestrictions")), zonal)
                if restrictions == [{"type": "Zone", "values": ["eastus"]}]:
                    self.assertEqual(result["zonalRestrictions"][0]["zones"], [])

    def test_generic_sku_errors_and_incomplete_catalogues_never_claim_availability(self):
        entry = {"name": "Standard_LRS", "resourceType": "storageAccounts", "locations": ["eastus"]}
        base = f"/subscriptions/{SUBSCRIPTION}/providers/Microsoft.Storage/skus?api-version=2023-05-01"
        for response in (
            {"value": []}, {"skus": [entry]}, {"value": [None]},
            {"value": [{**entry, "locations": []}]},
            {"value": [{**entry, "resourceType": None}]},
            {"value": [{**entry, "restrictions": {}}]},
            {"value": [entry], "nextLink": base},
            {"value": [entry], "nextLink": "https://[invalid"},
            {"value": [entry], "nextLink": "/different/collection?skip=1"},
            app.CliError("SKU read denied"),
        ):
            with self.subTest(response=response):
                self.cli.provider_skus["Microsoft.Storage"] = response
                catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
                result = catalogue.sku("Microsoft.Storage/storageAccounts", "Standard_LRS", "eastus")
                self.assertEqual(result["status"], "unknown")
                if isinstance(response, app.CliError):
                    self.assertIn("SKU read denied", result["message"])
                    self.assertIn(base, result["evidence"])

    def test_provider_sku_pagination_stays_in_the_selected_azure_cloud(self):
        base = f"/subscriptions/{SUBSCRIPTION}/providers/Microsoft.Storage/skus"
        entry = {"name": "Standard_LRS", "resourceType": "storageAccounts", "locations": ["westus"]}
        self.cli.provider_skus["Microsoft.Storage"] = {
            "value": [entry],
            "nextLink": f"https://unrelated.example{base}?api-version=2023-05-01&skip=1",
        }
        self.cli.pages[f"{base}?api-version=2023-05-01&skip=1"] = {
            "value": [{**entry, "locations": ["eastus"]}],
        }
        self.assertEqual(self.catalogue.sku("Microsoft.Storage/storageAccounts", "Standard_LRS", "eastus")["status"], "passed")
        urls = [args[args.index("--url") + 1] for args in self.cli.calls if args[0] == "rest"]
        self.assertEqual(len(urls), 2)
        self.assertTrue(all(url.startswith(base) for url in urls))

    def test_appservice_sku_automatically_uses_extracted_worker_platform_and_caches_regions(self):
        plan = row(service="Microsoft.Web/serverfarms", size=None, sku="b1", platform="linux", kind="linux")
        self.assertEqual(self.catalogue.assess(plan, "eastus")["status"], "passed")
        self.assertEqual(self.catalogue.sku(plan["service"], "b1", "westus", platform="linux")["status"], "blocked")
        linux = next(args for args in self.cli.calls if args[0] == "appservice")
        self.assertIn("--linux-workers-enabled", linux)
        self.assertEqual(linux[linux.index("--sku") + 1], "B1")
        self.assertEqual(linux[-2:], ["--subscription", SUBSCRIPTION])
        self.assertEqual(sum(args[0] == "appservice" for args in self.cli.calls), 1)
        self.catalogue.sku(plan["service"], "B1", "eastus", platform="windows-container")
        self.assertIn("--hyperv-workers-enabled", self.cli.calls[-1])
        self.catalogue.sku(plan["service"], "B1", "eastus", platform="windows")
        self.assertFalse(any("workers-enabled" in arg for arg in self.cli.calls[-1]))

    def test_appservice_unknown_platform_empty_responses_and_errors_remain_unknown(self):
        result = self.catalogue.sku("Microsoft.Web/serverfarms", "B1", "eastus")
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(self.cli.calls, [])
        for response in ([], {"value": []}, [None], [{"name": None}], app.CliError("Worker catalogue read denied")):
            with self.subTest(response=response):
                self.cli.appservice_locations = response
                catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
                result = catalogue.sku("Microsoft.Web/serverfarms", "B1", "eastus", platform="linux")
                self.assertEqual(result["status"], "unknown")
                if isinstance(response, app.CliError):
                    self.assertIn("Worker catalogue read denied", result["message"])
                    self.assertIn("--linux-workers-enabled", result["evidence"])

    def test_catalog_errors_are_visible_and_cached_not_reported_as_absence(self):
        self.cli.failure = app.CliError("Access denied")
        for _ in range(2):
            result = self.catalogue.assess(row(size=None), "eastus")
            self.assertEqual(result["status"], "unknown")
            self.assertIn("Access denied", result["checks"][0]["message"])
        self.assertEqual(len(self.cli.calls), 1)

    def test_manual_target_checks_are_not_invalidated_by_unknown_configured_location(self):
        result = self.catalogue.assess(row(location=None, notes=[
            "Configured location is unresolved; comparison uses the selected target region."
        ]), "eastus")
        self.assertEqual(result["status"], "passed")

    def test_zone_numbers_are_not_mistaken_for_location_names(self):
        self.cli.compute[0]["restrictions"] = [{"type": "Zone", "values": ["1", "2"]}]
        result = self.catalogue.assess(row(), "eastus")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["checks"][-1]["zonalRestrictions"][0]["zones"], ["1", "2"])

    def test_documented_skus_require_live_region_support_and_show_their_basis(self):
        for service, sku in (
            ("Microsoft.OperationalInsights/workspaces", "PerGB2018"),
            ("Microsoft.Network/publicIPAddresses", "Standard"),
            ("Microsoft.Network/bastionHosts", "Standard"),
        ):
            with self.subTest(service=service):
                item = row(service=service, sku=sku, size=None)
                result = self.catalogue.assess(item, "eastus")
                self.assertEqual(result["status"], "passed")
                check = next(check for check in result["checks"] if check["kind"] == "sku")
                self.assertEqual(check["basis"], "documentation")
                self.assertTrue(check["documentation"]["url"].startswith("https://learn.microsoft.com/"))
                self.assertTrue(check["documentation"]["reviewedAt"])
                self.assertIn("not a live SKU-eligibility response", check["message"])
                self.assertIn("az provider show", check["evidence"])
                self.assertEqual(self.catalogue.assess(item, "westus")["status"], "blocked")
        self.assertEqual(sum(args[:2] == ["account", "show"] for args in self.cli.calls), 1)
        self.assertTrue(all(args[args.index("--subscription") + 1] == SUBSCRIPTION for args in self.cli.calls))

    def test_documented_sku_does_not_override_empty_regional_metadata(self):
        self.cli.provider_locations = []
        result = self.catalogue.assess(row(service="Microsoft.Network/bastionHosts", sku="Standard", size=None), "eastus")
        self.assertEqual(result["status"], "unknown")
        self.assertTrue(all(check["status"] == "unknown" for check in result["checks"]))

    def test_documented_rules_are_not_applied_to_unverified_or_sovereign_clouds(self):
        for cloud in (None, "AzureUSGovernment"):
            with self.subTest(cloud=cloud):
                self.cli.cloud = cloud
                catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
                result = catalogue.assess(row(service="Microsoft.Network/bastionHosts", sku="Standard", size=None), "eastus")
                self.assertEqual(result["status"], "unknown")
                self.assertIn("public cloud only", result["checks"][-1]["message"])
        original_run = self.cli.run

        def denied(args):
            if args[:2] == ["account", "show"]:
                raise app.CliError("Cloud read denied")
            return original_run(args)

        with patch.object(self.cli, "run", side_effect=denied):
            result = Catalogue(self.cli, SUBSCRIPTION, app.CliError).assess(
                row(service="Microsoft.Network/bastionHosts", sku="Standard", size=None), "eastus",
            )
        self.assertEqual(result["status"], "unknown")
        self.assertIn("Cloud read denied", result["checks"][-1]["message"])

    def test_documented_rules_leave_restricted_or_unsupported_variants_unknown(self):
        for service, sku, tier in (
            ("Microsoft.OperationalInsights/workspaces", "Free", None),
            ("Microsoft.Network/bastionHosts", "Developer", None),
            ("Microsoft.Network/publicIPAddresses", "StandardV2", None),
            ("Microsoft.Network/publicIPAddresses", "Standard", "Global"),
        ):
            with self.subTest(service=service, sku=sku, tier=tier):
                result = self.catalogue.assess(row(service=service, sku=sku, size=None, skuTier=tier), "eastus")
                self.assertEqual(result["status"], "unknown")
                self.assertEqual(result["checks"][-1]["kind"], "sku")
                self.assertNotIn("basis", result["checks"][-1])

    def test_documented_sku_rule_does_not_hide_unexpanded_source_inputs(self):
        result = self.catalogue.assess(row(
            service="Microsoft.Network/bastionHosts", sku="Standard", size=None,
            notes=["External module internals/defaults are not expanded; only declared inputs are checked."],
        ), "eastus")
        self.assertEqual(result["status"], "unknown")
        self.assertTrue(any(check.get("basis") == "documentation" for check in result["checks"]))


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.cli = FakeCli()
        self.catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
        self.quotas = Quotas(self.catalogue)

    def assess(self, item, region="eastus"):
        return self.quotas.assess(self.catalogue.assess(item, region), region)

    def plan(self, **overrides):
        return row(service="Microsoft.Web/serverfarms", size=None, sku="B1", platform="linux", zoneRedundant=False, **overrides)

    def test_available_quota_is_limit_minus_used_and_not_an_unrelated_sku(self):
        result = self.assess(self.plan())
        self.assertEqual(result["supportStatus"], "passed")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["quota"]["metrics"], [{
            "name": "B1", "label": "B1 VMs", "used": 3, "limit": 10,
            "available": 7, "unit": "Instances", "status": "passed",
        }])
        zonal = {**self.plan(), "sku": "P1v3", "zoneRedundant": True}
        self.assertEqual(self.assess(zonal)["quota"]["metrics"][0]["available"], 4)
        unknown = {**zonal, "zoneRedundant": None}
        unverified = self.assess(unknown)
        self.assertEqual(unverified["status"], "passed")
        self.assertEqual(unverified["quota"]["status"], "unknown")
        queries = [args for args in self.cli.calls if "/usages?" in " ".join(args)]
        self.assertEqual(len(queries), 1)
        self.assertTrue(all(args[-2:] == ["--subscription", SUBSCRIPTION] for args in self.cli.calls))

    def test_exhaustion_blocks_while_invalid_quota_stays_explicitly_unverified(self):
        for used, limit, available, status in (
            ("3", "10", 7, "passed"),
            (0, 0, 0, "blocked"),
            (10, 10, 0, "blocked"),
            (12, 10, 0, "blocked"),
            (None, 10, None, "unknown"),
            (0, -1, None, "unknown"),
            (0, "NaN", None, "unknown"),
            (True, 10, None, "unknown"),
        ):
            with self.subTest(used=used, limit=limit):
                self.cli.usages["Microsoft.Web"]["value"][0].update(currentValue=used, limit=limit)
                catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
                result = Quotas(catalogue).assess(catalogue.assess(self.plan(), "eastus"), "eastus")
                self.assertEqual(result["status"], "blocked" if status == "blocked" else "passed")
                self.assertEqual(result["quota"]["status"], status)
                self.assertEqual(result["quota"]["metrics"][0]["available"], available)

    def test_compute_quota_uses_exact_sku_family_and_keeps_shared_values_separate(self):
        self.cli.compute[0]["restrictions"] = [{"type": "Zone", "restrictionInfo": {"zones": ["2"]}}]
        self.cli.usages["Microsoft.Compute"]["value"][0]["currentValue"] = "20"
        self.cli.usages["Microsoft.Compute"]["value"][2]["currentValue"] = 5
        first = self.assess(row())
        second = self.assess(row(source="other.bicep:vm"))
        self.assertEqual(first["status"], "passed")
        self.assertEqual(first["checks"][-1]["zonalRestrictions"][0]["zones"], ["2"])
        metrics = {entry["name"]: entry["available"] for entry in first["quota"]["metrics"]}
        self.assertEqual(metrics, {"cores": 80, "virtualMachines": 25000, "standardDASv5Family": 95})
        self.assertEqual(first["quota"]["metrics"], second["quota"]["metrics"])
        self.assertEqual(sum(args[:2] == ["vm", "list-skus"] for args in self.cli.calls), 1)
        self.assertEqual(sum("/usages?" in " ".join(args) for args in self.cli.calls), 1)

    def test_missing_family_and_aks_limits_keep_quota_unknown_without_downgrading_support(self):
        del self.cli.compute[0]["family"]
        result = self.assess(row())
        self.assertEqual(result["supportStatus"], "passed")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["quota"]["status"], "unknown")
        self.assertEqual(len(result["quota"]["metrics"]), 2)
        self.assertIn("family", result["quota"]["message"])
        self.cli.compute[0]["family"] = "standardDASv5Family"
        aks = self.assess(row(service="Microsoft.ContainerService/managedClusters"))
        self.assertEqual(aks["status"], "passed")
        self.assertEqual(aks["quota"]["status"], "unknown")
        self.assertIn("AKS-specific", aks["quota"]["message"])

    def test_quota_queries_are_region_specific_and_errors_are_visible_and_cached(self):
        self.assess(self.plan())
        self.cli.usages["Microsoft.Web"] = app.CliError("Quota read denied in westus")
        result = self.assess(self.plan(), "westus")
        self.assess(self.plan(), "westus")
        self.assertEqual(result["quota"]["status"], "unknown")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["quota"]["metrics"], [])
        self.assertIn("Quota read denied", result["quota"]["message"])
        urls = [args[args.index("--url") + 1] for args in self.cli.calls if "/usages?" in " ".join(args)]
        self.assertEqual(len(urls), 2)
        self.assertIn("/locations/eastus/", urls[0])
        self.assertIn("/locations/westus/", urls[1])

    def test_automatic_provider_quota_discovery_requires_a_safe_counter_match(self):
        self.cli.providers["Contoso.Example"] = ["widgets", "locations/usages"]
        self.cli.usages["Contoso.Example"] = {"value": [
            {"name": {"value": "widgets"}, "currentValue": 1, "limit": 5, "unit": "Count"},
            {"name": {"value": "gadgets"}, "currentValue": 5, "limit": 5, "unit": "Count"},
        ]}
        item = row(service="Contoso.Example/widgets", size=None)
        self.assertEqual(self.assess(item)["quota"]["metrics"][0]["available"], 4)
        unmatched = row(service="Contoso.Example/other", size=None)
        self.assertEqual(self.assess(unmatched)["quota"]["status"], "unknown")
        self.assertEqual(self.assess(unmatched)["quota"]["metrics"], [])

    def test_partial_or_ambiguous_quota_data_remains_unverified(self):
        entry = self.cli.usages["Microsoft.Web"]["value"][0]
        for response in (
            {"value": []}, {"value": [entry, entry]},
            {"value": [entry], "nextLink": "/outside/collection"},
            {"value": [{**entry, "unit": None}]},
        ):
            with self.subTest(response=response):
                self.cli.usages["Microsoft.Web"] = response
                catalogue = Catalogue(self.cli, SUBSCRIPTION, app.CliError)
                result = Quotas(catalogue).assess(catalogue.assess(self.plan(), "eastus"), "eastus")
                self.assertEqual(result["quota"]["status"], "unknown")
                self.assertEqual(result["status"], "passed")

    def test_unverified_quota_only_allows_green_when_support_is_established(self):
        self.cli.usages["Microsoft.Web"] = app.CliError("Quota API unavailable")
        supported = self.assess(self.plan())
        self.assertEqual(supported["status"], "passed")
        self.assertEqual(supported["quota"]["status"], "unknown")
        self.assertEqual(supported["quota"]["metrics"], [])
        self.assertIn("Quota API unavailable", supported["quota"]["message"])
        unresolved = self.assess({**self.plan(), "notes": ["The SKU expression is unresolved."]})
        self.assertEqual(unresolved["supportStatus"], "unknown")
        self.assertEqual(unresolved["status"], "unknown")
        self.assertEqual(unresolved["quota"]["status"], "unknown")


class ApplicationTests(Fixture):
    def setUp(self):
        super().setUp()
        self.cli = FakeCli()
        self.application = app.Application(self.cli)
        self.addCleanup(self.application.close)
        self.write("main.bicep", """
param ignored string
resource vm 'Microsoft.Compute/virtualMachines@2024-01-01' = {
 location: 'eastus'
 properties: { hardwareProfile: { vmSize: 'Standard_D2as_v5' } }
}
""")
        self.source = self.application.inspect({"path": str(self.root)})

    def payload(self):
        return {"sourceId": self.source["sourceId"], "template": "main.bicep",
                "subscription": SUBSCRIPTION, "region": "eastus", "alternatives": ["westus"]}

    def test_comparison_completes_without_location_parameter_resource_group_or_other_inputs(self):
        job_id = self.application.start_check(self.payload())
        deadline = time.monotonic() + 5
        while self.application.get_job(job_id)["status"] == "running" and time.monotonic() < deadline:
            threading.Event().wait(0.01)
        job = self.application.get_job(job_id)
        self.assertEqual(job["status"], "completed")
        self.assertEqual([item["status"] for item in job["results"]], ["passed", "blocked"])
        self.assertEqual([
            args[args.index("--location") + 1] for args in self.cli.calls if args[:2] == ["vm", "list-skus"]
        ], ["eastus", "westus"])
        self.assertEqual(job["results"][1]["details"]["services"][0]["location"], "eastus")
        checked = job["results"][0]["details"]["services"][0]
        self.assertEqual(checked["supportStatus"], "passed")
        self.assertEqual(checked["quota"]["metrics"][0]["available"], 100)
        self.assertIn("quota", job["results"][0]["coverage"])
        self.assertEqual(len(job["results"][0]["details"]["quotas"]), 1)
        self.assertFalse(any(args[0] in {"bicep", "deployment", "group"} for args in self.cli.calls))

    def test_path_discovery_and_upload_traversal_protection(self):
        self.write("dev.bicepparam", "using './main.bicep'\nparam ignored = readEnvironmentVariable('NOT_REQUIRED')\n")
        source = self.application.inspect({"path": str(self.root)})
        self.assertIn("dev.bicepparam", source["parameterFiles"])
        for path in ("../escape.bicep", "C:\\outside.bicep", "\\\\server\\share\\bad.bicep"):
            with self.subTest(path=path), self.assertRaises(app.AppError):
                self.application.inspect({"files": [{"path": path, "content": ""}]})

    def test_uploaded_environment_parameter_functions_are_not_executed_or_rejected(self):
        source = self.application.inspect({"files": [
            {"path": "demo/main.bicep", "content": self.root.joinpath("main.bicep").read_text(encoding="utf-8")},
            {"path": "demo/dev.bicepparam", "content": "using './main.bicep'\nparam ignored = readEnvironmentVariable('NOT_REQUIRED')\n"},
        ]})
        inventory = self.application.inventory({
            "sourceId": source["sourceId"], "template": "demo/main.bicep",
            "parametersFile": "demo/dev.bicepparam",
        })
        self.assertEqual(inventory["services"][0]["size"], "Standard_D2as_v5")
        self.assertEqual(self.cli.calls, [])

    def test_http_inventory_and_guards(self):
        server = app.LocalServer(("127.0.0.1", 0), app.make_handler(self.application))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def request(path, headers=None, body=None):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    connection.request("POST" if body is not None else "GET", path, body=body, headers=headers or {})
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()

            self.assertEqual(request("/api/status")[0], 403)
            headers = {"X-Session-Token": self.application.token, "Content-Type": "application/json"}
            self.assertEqual(request("/api/status", {**headers, "Origin": "https://example.com"})[0], 403)
            status, inventory = request("/api/inventory", headers, json.dumps(self.payload()))
            self.assertEqual(status, 200)
            self.assertEqual(inventory["services"][0]["size"], "Standard_D2as_v5")
            status, started = request("/api/check", headers, json.dumps(self.payload()))
            self.assertEqual(status, 202)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status, job = request(f"/api/jobs/{started['jobId']}", headers)
                if job["status"] != "running":
                    break
                threading.Event().wait(0.01)
            self.assertEqual(status, 200)
            self.assertEqual(job["status"], "completed")
            for path in ("/api/login", "/api/logout", "/api/validate"):
                self.assertEqual(request(path, headers, "{}")[0], 404)
            with self.assertRaises(OSError):
                app.LocalServer(("127.0.0.1", server.server_port), app.make_handler(self.application))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_existing_cli_profile_is_inherited_and_never_changed(self):
        with patch.dict(os.environ, {"AZURE_CONFIG_DIR": str(self.root / "azure")}):
            cli = app.AzureCli()
        self.assertEqual(cli.env["AZURE_CONFIG_DIR"], str(self.root / "azure"))
        with patch.object(cli, "run", return_value=[{"id": SUBSCRIPTION}]) as run:
            self.assertTrue(cli.status()["signedIn"])
            run.assert_called_once_with(["account", "list"])


if __name__ == "__main__":
    unittest.main()
