"""Read-only subscription/region quota headroom, separate from SKU support."""

import math
import re

from catalogue import normalized


def quota_number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return int(number) if number.is_integer() else number


def counter_name(record):
    name = record.get("name")
    return name.get("value") if isinstance(name, dict) else name


def quota_metric(record):
    name = counter_name(record)
    local = record.get("name")
    label = local.get("localizedValue") if isinstance(local, dict) else None
    used, limit = quota_number(record.get("currentValue")), quota_number(record.get("limit"))
    unit = record.get("unit")
    unit = unit if isinstance(unit, str) and unit.strip() else None
    available = max(0, limit - used) if used is not None and limit is not None else None
    status = "unknown" if available is None or unit is None else "blocked" if available == 0 else "passed"
    return {
        "name": name, "label": label or name, "used": used, "limit": limit,
        "available": available, "unit": unit, "status": status,
    }


class Quotas:
    def __init__(self, catalogue):
        self.catalogue = catalogue
        self.reports = {}

    def usage(self, namespace, resource_type, region):
        key = (namespace.lower(), region)
        if key not in self.reports:
            scope = f"/subscriptions/{self.catalogue.subscription}/providers/{namespace}/locations/{region}"
            report = {"provider": namespace, "region": region, "scope": scope, "records": [], "error": None}
            report["evidence"] = f"Azure CLI: az provider show --namespace {namespace} --subscription {self.catalogue.subscription}"
            try:
                version = self.catalogue.api_version(namespace, resource_type, "locations/usages")
                if not version:
                    raise self.catalogue.cli_error("No API version was advertised for regional quota discovery.")
                path = f"{scope}/usages"
                report["evidence"] = f"Azure CLI: az rest --method get --url {path}?api-version={version} --subscription {self.catalogue.subscription}"
                records = self.catalogue.collection(path, version)
                if not records or any(not isinstance(record, dict) for record in records):
                    raise self.catalogue.cli_error("Azure returned no complete regional usage/quota counters.")
                report["records"] = records
            except self.catalogue.cli_error as exc:
                report["error"] = str(exc)
            self.reports[key] = report
        return self.reports[key]

    def assess(self, item, region):
        service = item["service"]
        namespace, separator, resource_type = service.partition("/")
        compute = (
            service.lower() in {"microsoft.compute/virtualmachines", "microsoft.compute/virtualmachinescalesets"}
            or service.lower().startswith("microsoft.containerservice/managedclusters")
        )
        if compute:
            namespace, resource_type = "Microsoft.Compute", "virtualMachines"
        quota = {
            "status": "unknown", "metrics": [], "scope": None,
            "message": "The resource provider could not be identified for quota discovery.",
            "evidence": "Source inventory",
        }
        if separator and not service.startswith("module:"):
            report = self.usage(namespace, resource_type, region)
            quota.update(scope=report["scope"], evidence=report["evidence"])
            if report["error"]:
                quota["message"] = f"Available quota is unverified. Azure reported: {report['error']}"
            else:
                required = []
                family_error = None
                identifiers = {normalized(resource_type), normalized(service)}
                sku = item.get("sku")
                if sku:
                    identifiers.update({normalized(sku + resource_type), normalized(sku + "Sku" + resource_type)})
                if compute:
                    required = ["cores", "virtualMachines"]
                    size = item.get("size")
                    family = None
                    if isinstance(size, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", size):
                        try:
                            skus = self.catalogue.compute_skus(size, region)
                            match = next((
                                entry for entry in skus
                                if isinstance(entry, dict) and str(entry.get("name", "")).lower() == size.lower()
                            ), None) if isinstance(skus, list) else None
                            family = match.get("family") if match else None
                        except self.catalogue.cli_error as exc:
                            family_error = str(exc)
                    required.append(family if isinstance(family, str) and family else "Unresolved VM size family")
                    identifiers = {normalized(name) for name in required}
                elif service.lower() == "microsoft.web/serverfarms":
                    if sku and item.get("zoneRedundant") is not None:
                        required = [sku + ("_AZ" if item["zoneRedundant"] else "")]
                    else:
                        required = ["Unresolved App Service SKU/zone placement"]
                    identifiers = {normalized(name) for name in required}
                records = {}
                for record in report["records"]:
                    name = counter_name(record)
                    if isinstance(name, str) and normalized(name) in identifiers:
                        records.setdefault(normalized(name), []).append(record)
                metrics = [quota_metric(matches[0]) for matches in records.values() if len(matches) == 1]
                missing = [name for name in required if len(records.get(normalized(name), [])) != 1]
                ambiguous = any(len(matches) != 1 for matches in records.values())
                quota["metrics"] = metrics
                states = {metric["status"] for metric in metrics}
                quota["status"] = (
                    "blocked" if "blocked" in states
                    else "unknown" if missing or ambiguous or not metrics or "unknown" in states
                    else "passed"
                )
                if quota["status"] == "blocked":
                    quota["message"] = "At least one matched quota counter has no available headroom."
                elif missing:
                    detail = f"VM-family quota lookup failed: {family_error}. " if family_error else ""
                    quota["message"] = detail + f"Quota counters could not be verified: {', '.join(missing)}."
                elif ambiguous or "unknown" in states:
                    quota["message"] = "Azure returned ambiguous counters or unsupported usage/limit/unit values. Unknown is not zero or unlimited."
                elif not metrics:
                    quota["message"] = "Azure returned provider counters, but none could be safely matched to this resource/SKU. See raw regional quota evidence."
                else:
                    quota["message"] = "Matched counters have available quota. Shared limits are not additive; requested quantities and live capacity are not evaluated."
                if compute and service.lower().startswith("microsoft.containerservice/"):
                    if quota["status"] == "passed":
                        quota["status"] = "unknown"
                    quota["message"] += " These are Compute quotas only; AKS-specific quota is unverified."
        support = item["status"]
        states = {support, quota["status"]}
        status = "blocked" if "blocked" in states else "unknown" if "unknown" in states else "passed"
        return {**item, "supportStatus": support, "quota": quota, "status": status}

    def regional_reports(self, region):
        return [report for (_, report_region), report in self.reports.items() if report_region == region]
