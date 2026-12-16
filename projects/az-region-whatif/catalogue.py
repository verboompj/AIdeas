"""Subscription-scoped, read-only regional availability checks."""

import re


REGIONAL_SKU_RULES = {
    "microsoft.operationalinsights/workspaces": {
        "skus": {"pergb2018"},
        "url": "https://learn.microsoft.com/en-us/azure/azure-monitor/logs/quick-create-workspace",
        "rule": "PerGB2018 is the default pay-as-you-go tier for new workspaces in supported regions.",
    },
    "microsoft.network/publicipaddresses": {
        "skus": {"standard"},
        "url": "https://learn.microsoft.com/en-us/azure/virtual-network/ip-services/public-ip-addresses",
        "rule": "Standard public IPs support regional deployment, with or without availability zones.",
    },
    "microsoft.network/bastionhosts": {
        "skus": {"basic", "standard", "premium"},
        "url": "https://learn.microsoft.com/en-us/azure/bastion/bastion-sku-comparison#regional-availability",
        "rule": "Basic, Standard and Premium are available wherever Azure Bastion is supported.",
    },
}
DOCUMENTATION_REVIEWED = "2026-12-16"


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


class Catalogue:
    def __init__(self, cli, subscription, cli_error):
        self.cli = cli
        self.subscription = subscription
        self.cli_error = cli_error
        self.cache = {}

    def query(self, key, command):
        if key not in self.cache:
            try:
                self.cache[key] = self.cli.run(command + ["--subscription", self.subscription])
            except self.cli_error as exc:
                self.cache[key] = exc
        result = self.cache[key]
        if isinstance(result, self.cli_error):
            raise result
        return result

    @staticmethod
    def check(kind, status, message, evidence):
        return {"kind": kind, "status": status, "message": message, "evidence": evidence}

    def service(self, service, region):
        if "/" not in service or service.startswith("module:"):
            return self.check("service", "unknown", "Service type could not be identified.", "Source inventory")
        namespace, resource_type = service.split("/", 1)
        provider = self.query(
            ("provider", namespace.lower()),
            ["provider", "show", "--namespace", namespace],
        )
        entries = provider.get("resourceTypes", []) if isinstance(provider, dict) else []
        entry = next((item for item in entries if item.get("resourceType", "").lower() == resource_type.lower()), None)
        locations = entry.get("locations", []) if entry else []
        evidence = (
            f"Azure CLI: az provider show --namespace {namespace} --subscription {self.subscription}; "
            f"resourceTypes.locations compared with {region}"
        )
        if not locations:
            return self.check("service", "unknown", "No regional availability information was returned for this type.", evidence)
        available = {normalized(location) for location in locations}
        if "global" in available or normalized(region) in available:
            return self.check("service", "passed", "Service is listed in this region (or globally).", evidence)
        return self.check("service", "blocked", "Service is not listed in this region.", evidence)

    def compute_size(self, size, region):
        evidence = (
            f"Azure CLI: az vm list-skus --subscription {self.subscription} --location {region} "
            f"--size {size} --resource-type virtualMachines --all"
        )
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", size):
            return self.check("size", "unknown", "The compute size is unresolved or not a literal SKU.", "Source inventory; no Compute query was made")
        skus = self.query(
            ("compute", region, size),
            ["vm", "list-skus", "--location", region, "--size", size,
             "--resource-type", "virtualMachines", "--all"],
        )
        if not isinstance(skus, list):
            return self.check("size", "unknown", "Azure returned an unsupported compute catalog response.", evidence)
        match = next((sku for sku in skus if sku.get("name", "").lower() == size.lower()), None)
        if not match:
            return self.check("size", "blocked", f"{size} is not listed for this subscription/region.", evidence)
        has_zone_restrictions = False
        for restriction in match.get("restrictions", []):
            kind = restriction.get("type", "").lower()
            locations = restriction.get("restrictionInfo", {}).get("locations", [])
            if not locations and kind == "location":
                locations = restriction.get("values", [])
            applies = not locations or normalized(region) in {normalized(location) for location in locations}
            if kind == "location" and applies:
                return self.check("size", "blocked", f"{size} has a location/subscription restriction: {restriction.get('reasonCode', 'restricted')}.", evidence)
            if kind == "zone" and applies:
                has_zone_restrictions = True
        if has_zone_restrictions:
            return self.check("size", "unknown", f"{size} is listed but has zone restrictions; placement within the region is not established.", evidence)
        return self.check("size", "passed", f"{size} is listed without reported regional/subscription restrictions.", evidence)

    def documented_sku(self, service, sku, region, tier):
        rule = REGIONAL_SKU_RULES[service.lower()]
        documentation = {"url": rule["url"], "reviewedAt": DOCUMENTATION_REVIEWED}
        evidence = f"Microsoft regional SKU rule reviewed {DOCUMENTATION_REVIEWED}: {rule['url']}"
        if sku.lower() not in rule["skus"]:
            return {
                **self.check("sku", "unknown", f"{sku} is not covered by the reviewed regional SKU rule; legacy, restricted or other tiers require separate evidence.", evidence),
                "documentation": documentation,
            }
        if service.lower() == "microsoft.network/publicipaddresses" and tier and tier.lower() != "regional":
            return {
                **self.check("sku", "unknown", f"Public IP tier {tier} is not covered. Global-tier home-region and other placement requirements are not checked.", evidence),
                "documentation": documentation,
            }
        account = self.query(("account-cloud",), ["account", "show"])
        cloud = account.get("environmentName") if isinstance(account, dict) else None
        if cloud != "AzureCloud":
            return {
                **self.check("sku", "unknown", "These documentation rules cover Azure public cloud only; the selected subscription cloud is different or unverified.", evidence),
                "documentation": documentation,
            }
        regional = self.service(service, region)
        if regional["status"] == "passed":
            message = (
                f"{sku}: {rule['rule']} The live CLI service-region check passed for {region}. "
                "Documentation-backed regional support, not a live SKU-eligibility response."
            )
        else:
            message = f"The documented SKU rule cannot establish support in {region}: {regional['message']}"
        return {
            **self.check("sku", regional["status"], message, f"{regional['evidence']}; {evidence}"),
            "basis": "documentation", "documentation": documentation,
        }

    def sku(self, service, sku, region, tier=None):
        if service.lower() in REGIONAL_SKU_RULES:
            return self.documented_sku(service, sku, region, tier)
        if service.lower() != "microsoft.storage/storageaccounts":
            return self.check("sku", "unknown", f"No SKU-specific availability adapter for {service}; service availability alone does not verify {sku}.", "Not checked")
        evidence = (
            f"Azure CLI: az rest --method get --subscription {self.subscription} --url "
            f"/subscriptions/{self.subscription}/providers/Microsoft.Storage/skus?api-version=2023-05-01; "
            f"SKU locations compared with {region}"
        )
        response = self.query(
            ("storage-skus",),
            ["rest", "--method", "get", "--url",
             f"/subscriptions/{self.subscription}/providers/Microsoft.Storage/skus?api-version=2023-05-01"],
        )
        if not isinstance(response, dict) or not isinstance(response.get("value"), list) or response.get("nextLink"):
            return self.check("sku", "unknown", "Storage SKU catalog response was incomplete or unsupported.", evidence)
        matches = [item for item in response["value"] if item.get("name", "").lower() == sku.lower() and item.get("resourceType", "").lower() == "storageaccounts"]
        supported = [item for item in matches if normalized(region) in {normalized(location) for location in item.get("locations", [])}]
        if not supported:
            return self.check("sku", "blocked", f"{sku} is not listed for storage accounts in this region.", evidence)
        if any(item.get("restrictions") for item in supported):
            return self.check("sku", "unknown", f"{sku} is listed with restrictions that have not been resolved.", evidence)
        return self.check("sku", "passed", f"{sku} is listed for this region.", evidence)

    def assess(self, item, region):
        checks = []
        try:
            checks.append(self.service(item["service"], region))
        except self.cli_error as exc:
            checks.append(self.check("service", "unknown", str(exc), "Azure catalog request failed"))
        if item["size"]:
            service = item["service"].lower()
            if service.startswith("microsoft.compute/") or service.startswith("microsoft.containerservice/managedclusters"):
                try:
                    checks.append(self.compute_size(item["size"], region))
                except self.cli_error as exc:
                    checks.append(self.check("size", "unknown", str(exc), "Azure catalog request failed"))
            else:
                checks.append(self.check("size", "unknown", "Size-specific catalog is not supported for this service.", "Not checked"))
        if item["sku"]:
            try:
                checks.append(self.sku(item["service"], item["sku"], region, item.get("skuTier")))
            except self.cli_error as exc:
                checks.append(self.check("sku", "unknown", str(exc), "Azure catalog request failed"))
        unresolved = [
            note for note in item["notes"]
            if note != "Configured location is unresolved; comparison uses the selected target region."
        ]
        if unresolved:
            checks.append(self.check("inventory", "unknown", " ".join(unresolved), "Source inventory"))
        statuses = {check["status"] for check in checks}
        status = "blocked" if "blocked" in statuses else "unknown" if "unknown" in statuses else "passed"
        return {**item, "status": status, "checks": checks}
