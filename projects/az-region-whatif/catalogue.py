"""Subscription-scoped, read-only regional availability checks."""

import re
from urllib.parse import urlsplit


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

    def api_version(self, namespace, resource_type, collection_type):
        provider = self.query(("provider", namespace.lower()), ["provider", "show", "--namespace", namespace])
        entries = provider.get("resourceTypes") if isinstance(provider, dict) else None
        if not isinstance(entries, list) or any(
            not isinstance(item, dict) or not isinstance(item.get("resourceType"), str)
            for item in entries
        ):
            raise self.cli_error("Azure returned unsupported provider metadata.")
        metadata = next((item for item in entries if item["resourceType"].lower() == collection_type.lower()), None)
        if metadata is None:
            metadata = next((item for item in entries if item["resourceType"].lower() == resource_type.lower()), {})
        advertised = metadata.get("apiVersions")
        versions = sorted((
            version for version in (advertised if isinstance(advertised, list) else [])
            if isinstance(version, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-preview)?", version)
        ), reverse=True)
        return next((value for value in versions if not value.endswith("-preview")), versions[0] if versions else None)

    def collection(self, path, version):
        url = f"{path}?api-version={version}"
        items, visited = [], set()
        for _ in range(20):
            visited.add(url)
            response = self.query(("collection", url), ["rest", "--method", "get", "--url", url])
            if not isinstance(response, dict) or not isinstance(response.get("value"), list):
                raise self.cli_error("Azure returned an unsupported collection response.")
            items.extend(response["value"])
            next_link = response.get("nextLink")
            if next_link is None or next_link == "":
                return items
            if not isinstance(next_link, str):
                raise self.cli_error("Azure returned an invalid continuation link; results are incomplete.")
            try:
                next_page = urlsplit(next_link)
            except ValueError as exc:
                raise self.cli_error("Azure returned an invalid continuation URL; results are incomplete.") from exc
            if next_page.scheme not in {"", "https"} or next_page.path.lower() != path.lower() or next_page.fragment:
                raise self.cli_error("Azure collection continuation is outside the discovered collection; results are incomplete.")
            # Keep continuation requests on the CLI's Azure cloud, never on a supplied host.
            url = next_page.path + (f"?{next_page.query}" if next_page.query else "")
            if url in visited:
                raise self.cli_error("Azure repeated a collection page; results are incomplete.")
        raise self.cli_error("Azure collection exceeded the pagination limit; results are incomplete.")

    def compute_skus(self, size, region):
        return self.query(
            ("compute", region, size),
            ["vm", "list-skus", "--location", region, "--size", size,
             "--resource-type", "virtualMachines", "--all"],
        )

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

    def restriction_check(self, restrictions, region, kind, name, evidence):
        if not isinstance(restrictions, list):
            return self.check(kind, "unknown", f"{name} has an unsupported restrictions response.", evidence)
        zonal, blocked, unresolved = [], None, False
        for restriction in restrictions:
            if not isinstance(restriction, dict):
                unresolved = True
                continue
            restriction_type = restriction.get("type")
            info = restriction.get("restrictionInfo", {})
            if not isinstance(restriction_type, str) or not isinstance(info, dict):
                unresolved = True
                continue
            restriction_type = restriction_type.lower()
            locations = info.get("locations", [])
            values = restriction.get("values", [])
            # Zone values may be region names or numeric zone IDs.
            if not locations and restriction_type == "location":
                locations = values
            elif not locations and restriction_type == "zone" and isinstance(values, list) and values:
                if all(isinstance(value, str) and not value.isdigit() for value in values):
                    locations = values
            if not isinstance(locations, list) or any(not isinstance(location, str) or not normalized(location) for location in locations):
                unresolved = True
                continue
            applicable = {normalized(location) for location in locations}
            if applicable and "global" not in applicable and normalized(region) not in applicable:
                continue
            reason = restriction.get("reasonCode")
            reason = reason if isinstance(reason, str) and reason else "Reason not reported"
            if restriction_type == "location":
                blocked = reason
            elif restriction_type == "zone":
                zones = info.get("zones")
                if not isinstance(zones, list) or not zones or any(not isinstance(zone, str) or not zone for zone in zones):
                    zones = [value for value in values if isinstance(value, str) and value.isdigit()] if isinstance(values, list) else []
                zonal.append({"region": region, "zones": sorted(set(zones)), "reasonCode": reason})
            else:
                unresolved = True
        if blocked:
            result = self.check(kind, "blocked", f"{name} has a location/subscription restriction: {blocked}.", evidence)
        elif unresolved:
            result = self.check(kind, "unknown", f"{name} has restrictions that could not be interpreted.", evidence)
        elif zonal:
            result = self.check(kind, "passed", f"{name} is listed regionally with zonal restrictions. See the zonal remarks; requested-zone placement and zonal capacity are not verified.", evidence)
        else:
            return None
        if zonal:
            result["zonalRestrictions"] = zonal
        return result

    def compute_size(self, size, region):
        evidence = (
            f"Azure CLI: az vm list-skus --subscription {self.subscription} --location {region} "
            f"--size {size} --resource-type virtualMachines --all"
        )
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", size):
            return self.check("size", "unknown", "The compute size is unresolved or not a literal SKU.", "Source inventory; no Compute query was made")
        skus = self.compute_skus(size, region)
        if not isinstance(skus, list):
            return self.check("size", "unknown", "Azure returned an unsupported compute catalog response.", evidence)
        match = next((sku for sku in skus if sku.get("name", "").lower() == size.lower()), None)
        if not match:
            return self.check("size", "blocked", f"{size} is not listed for this subscription/region.", evidence)
        restricted = self.restriction_check(match.get("restrictions", []), region, "size", size, evidence)
        if restricted:
            return restricted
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

    def appservice_sku(self, sku, region, platform):
        worker_flags = {
            "windows": [],
            "linux": ["--linux-workers-enabled"],
            "windows-container": ["--hyperv-workers-enabled"],
        }
        if platform not in worker_flags:
            return self.check("sku", "unknown", "The App Service worker platform could not be resolved from kind/reserved/hyperV; a Windows-only lookup would not verify this plan.", "Source inventory")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", sku):
            return self.check("sku", "unknown", "The App Service SKU is not a literal SKU name.", "Source inventory; no App Service query was made")
        command = ["appservice", "list-locations", "--sku", sku.upper(), *worker_flags[platform]]
        evidence = f"Azure CLI: az {' '.join(command)} --subscription {self.subscription}; compared with {region}"
        try:
            locations = self.query(("appservice-skus", sku.upper(), platform), command)
        except self.cli_error as exc:
            return self.check("sku", "unknown", str(exc), evidence)
        if not isinstance(locations, list) or not locations or any(
            not isinstance(item, dict) or not isinstance(item.get("name"), str) or not normalized(item["name"])
            for item in locations
        ):
            return self.check("sku", "unknown", "App Service returned an empty or unsupported SKU/worker-region catalogue.", evidence)
        supported = normalized(region) in {normalized(item["name"]) for item in locations}
        message = (
            f"{sku} ({platform} workers) is {'listed' if supported else 'not listed'} in {region} "
            "by the subscription-scoped App Service SKU/location lookup. "
            "This is regional offering evidence; quota is reported separately and live allocation capacity is not established."
        )
        return self.check("sku", "passed" if supported else "blocked", message, evidence)

    def provider_sku(self, service, sku, region, resource_kind=None):
        if "/" not in service or service.startswith("module:"):
            return self.check("sku", "unknown", "The resource provider could not be identified for automatic SKU discovery.", "Source inventory")
        namespace, resource_type = service.split("/", 1)
        version = self.api_version(namespace, resource_type, "skus")
        if not version:
            return self.check("sku", "unknown", f"Azure provider metadata supplied no API version for automatic SKU discovery; regional service support alone cannot verify {sku}.", f"Azure CLI: az provider show --namespace {namespace} --subscription {self.subscription}")
        path = f"/subscriptions/{self.subscription}/providers/{namespace}/skus"
        url = f"{path}?api-version={version}"
        evidence = f"Azure CLI: az rest --method get --url {url} --subscription {self.subscription}; exact resource type, SKU and locations compared with {region}"
        try:
            items = self.collection(path, version)
        except self.cli_error as exc:
            return self.check("sku", "unknown", f"Automatic SKU catalogue discovery could not verify {sku}. Azure reported: {exc}", evidence)
        if not items or any(
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not item["name"].strip()
            or not isinstance(item.get("resourceType"), str)
            or not item["resourceType"].strip()
            or not isinstance(item.get("locations"), list)
            or not item["locations"]
            or any(not isinstance(location, str) or not normalized(location) for location in item["locations"])
            or ("restrictions" in item and not isinstance(item["restrictions"], list))
            for item in items
        ):
            return self.check("sku", "unknown", "Azure returned no complete, resource-type-qualified SKU/location catalogue; regional service support alone is insufficient.", evidence)
        typed = [item for item in items if item["resourceType"].lower() in {resource_type.lower(), service.lower()}]
        if not typed:
            return self.check("sku", "unknown", "The discovered SKU catalogue does not identify this resource type.", evidence)
        if resource_kind:
            if any(not isinstance(item.get("kind"), str) for item in typed):
                return self.check("sku", "unknown", "The SKU catalogue does not qualify the configured resource kind.", evidence)
            typed = [item for item in typed if item["kind"].lower() == resource_kind.lower()]
            if not typed:
                return self.check("sku", "unknown", "The SKU catalogue does not identify the configured resource kind.", evidence)
        supported = [
            item for item in typed if item["name"].lower() == sku.lower()
            and {normalized(region), "global"} & {normalized(location) for location in item["locations"]}
        ]
        if not supported:
            return self.check("sku", "blocked", f"{sku} is not listed for {service} in this region.", evidence)
        restricted = self.restriction_check(
            [restriction for item in supported for restriction in item.get("restrictions", [])],
            region, "sku", sku, evidence,
        )
        if restricted:
            return restricted
        return self.check("sku", "passed", f"{sku} is listed for this resource type and region. Quota is reported separately; live capacity is not established.", evidence)

    def sku(self, service, sku, region, tier=None, platform=None, resource_kind=None):
        if service.lower() == "microsoft.web/serverfarms":
            return self.appservice_sku(sku, region, platform)
        if service.lower() in REGIONAL_SKU_RULES:
            return self.documented_sku(service, sku, region, tier)
        return self.provider_sku(service, sku, region, resource_kind)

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
                checks.append(self.sku(item["service"], item["sku"], region, item.get("skuTier"), item.get("platform"), item.get("kind")))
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
