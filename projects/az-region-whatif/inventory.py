"""Best-effort, non-executing extraction of regional availability inputs."""

import json
from dataclasses import dataclass
from pathlib import Path
import re


TOKEN = re.compile(
    r"//[^\n]*|/\*[\s\S]*?\*/|'''[\s\S]*?'''|'(?:\\.|[^'\\])*'"
    r"|\n|[A-Za-z_$][\w$]*|\d+(?:\.\d+)?|[^\s]"
)
DECLARATIONS = {"param", "var", "resource", "module", "output", "type", "import", "targetScope"}
AVM_TYPES = {
    "resources/resource-group": "Microsoft.Resources/resourceGroups",
    "network/virtual-network": "Microsoft.Network/virtualNetworks",
    "network/virtual-network/subnet": "Microsoft.Network/virtualNetworks/subnets",
    "network/network-security-group": "Microsoft.Network/networkSecurityGroups",
    "network/public-ip-address": "Microsoft.Network/publicIPAddresses",
    "network/nat-gateway": "Microsoft.Network/natGateways",
    "network/private-dns-zone": "Microsoft.Network/privateDnsZones",
    "network/firewall-policy": "Microsoft.Network/firewallPolicies",
    "network/azure-firewall": "Microsoft.Network/azureFirewalls",
    "network/route-table": "Microsoft.Network/routeTables",
    "network/dns-resolver": "Microsoft.Network/dnsResolvers",
    "network/private-endpoint": "Microsoft.Network/privateEndpoints",
    "managed-identity/user-assigned-identity": "Microsoft.ManagedIdentity/userAssignedIdentities",
    "operational-insights/workspace": "Microsoft.OperationalInsights/workspaces",
    "insights/action-group": "Microsoft.Insights/actionGroups",
    "insights/scheduled-query-rule": "Microsoft.Insights/scheduledQueryRules",
    "insights/activity-log-alert": "Microsoft.Insights/activityLogAlerts",
    "insights/data-collection-rule": "Microsoft.Insights/dataCollectionRules",
    "container-registry/registry": "Microsoft.ContainerRegistry/registries",
    "key-vault/vault": "Microsoft.KeyVault/vaults",
    "storage/storage-account": "Microsoft.Storage/storageAccounts",
    "compute/virtual-machine": "Microsoft.Compute/virtualMachines",
    "container-service/managed-cluster": "Microsoft.ContainerService/managedClusters",
    "web/serverfarm": "Microsoft.Web/serverfarms",
}
SIZE_CONTAINERS = {
    "properties", "hardwareProfile", "agentPoolProfiles", "agentPoolProfile",
    "defaultAgentPoolProfile", "nodePools", "additionalNodePools", "virtualMachineProfile",
}


def tokens(text):
    return [match[0] for match in TOKEN.finditer(text)
            if not match[0].startswith(("//", "/*"))]


def group_end(items, start):
    stack = []
    pairs = {"{": "}", "[": "]", "(": ")"}
    for index in range(start, len(items)):
        token = items[index]
        if token in pairs:
            stack.append(pairs[token])
        elif stack and token == stack[-1]:
            stack.pop()
            if not stack:
                return index + 1
    return len(items)


def expression_end(items, start):
    index = start
    while index < len(items):
        if items[index] in {"{", "[", "("}:
            index = group_end(items, index)
        elif items[index] == "\n":
            return index
        else:
            index += 1
    return index


def unquote(text):
    if not text.startswith("'") or text.startswith("'''") or "${" in text:
        return None
    return text[1:-1].replace("\\'", "'").replace("\\\\", "\\")


@dataclass
class Expression:
    items: list
    context: dict


def fields(items, context):
    result = {}
    index = 1
    while index < len(items) - 1:
        key = items[index]
        if index + 1 < len(items) and items[index + 1] == ":":
            name = unquote(key) if key.startswith("'") else key
            start = index + 2
            end = start
            while end < len(items) - 1:
                if items[end] in {"{", "[", "("}:
                    end = group_end(items, end)
                elif items[end] in {"\n", ","}:
                    break
                elif end > start and end + 1 < len(items) and items[end + 1] == ":":
                    break
                else:
                    end += 1
            if name is not None:
                result[name] = Expression(items[start:end], context)
            index = end + 1 if end < len(items) and items[end] in {"\n", ","} else end
        else:
            index += 1
    return result


def resolve(value, depth=0):
    if depth > 24:
        return None
    if not isinstance(value, Expression):
        return value
    items = [token for token in value.items if token != "\n"]
    context = value.context
    if not items:
        return None
    if items[0] == "if" and len(items) > 1 and items[1] == "(":
        return resolve(Expression(items[group_end(items, 1):], context), depth + 1)
    if items[0] == "{" and items[-1] == "}":
        return fields(value.items, context)
    if items[0] == "[" and items[-1] == "]":
        if len(items) > 2 and items[1] == "for":
            try:
                in_index = items.index("in")
            except ValueError:
                return None
            index = in_index + 1
            while index < len(items):
                if items[index] in {"{", "[", "("}:
                    index = group_end(items, index)
                elif items[index] == ":":
                    break
                else:
                    index += 1
            sequence = resolve(Expression(items[in_index + 1:index], context), depth + 1)
            sequence = sequence if isinstance(sequence, list) else [None]
            return [
                Expression(items[index + 1:-1], {**context, items[2]: item})
                for item in sequence
            ]
        result, index = [], 1
        while index < len(value.items) - 1:
            if value.items[index] in {"\n", ","}:
                index += 1
                continue
            end = index + 1
            if value.items[index] in {"{", "[", "("}:
                end = group_end(value.items, index)
            result.append(Expression(value.items[index:end], context))
            index = end
        return result
    if len(items) == 1:
        token = items[0]
        if token.startswith("'"):
            return unquote(token)
        if token.isdigit():
            return int(token)
        if token in {"true", "false"}:
            return token == "true"
        return resolve(context.get(token), depth + 1)
    if len(items) % 2 == 1 and all(items[index] == "." for index in range(1, len(items), 2)):
        current = resolve(context.get(items[0]), depth + 1)
        for key in items[2::2]:
            current = resolve(current.get(key), depth + 1) if isinstance(current, dict) else None
        return current
    return None


def declarations(text, supplied=None):
    items = tokens(text)
    context, blocks = {}, []
    index = 0
    while index + 1 < len(items):
        kind = items[index]
        if kind not in {"param", "var", "resource", "module"}:
            index = group_end(items, index) if kind in {"{", "[", "("} else index + 1
            continue
        name, start = items[index + 1], index + 2
        while start < len(items) and items[start] not in {"=", "\n"}:
            start += 1
        if start >= len(items) or items[start] != "=":
            if kind == "param":
                context[name] = None
            index = start + 1
            continue
        start += 1
        while start < len(items) and items[start] == "\n":
            start += 1
        end = expression_end(items, start)
        expression = Expression(items[start:end], context)
        if kind in {"param", "var"}:
            context[name] = expression
        else:
            reference = unquote(items[index + 2])
            if reference and "existing" not in items[index + 3:start - 1]:
                blocks.append((kind, name, reference, expression))
        index = max(end + 1, index + 1)
    context.update(supplied or {})
    return context, blocks


def arm_resolve(value, context, variables, depth=0):
    if depth > 24 or not isinstance(value, str) or not value.startswith("["):
        return value if depth <= 24 else None
    match = re.fullmatch(r"\[\s*(parameters|variables)\('([^']+)'\)((?:\.\w+)*)\s*\]", value, re.I)
    if not match:
        return None
    mapping = context if match[1].lower() == "parameters" else variables
    result = arm_resolve(mapping.get(match[2]), context, variables, depth + 1)
    for part in match[3].split(".")[1:]:
        result = arm_resolve(result.get(part), context, variables, depth + 1) if isinstance(result, dict) else None
    return result


class Inventory:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.services = []
        self.warnings = []
        self.active = set()

    def path(self, parent, reference):
        path = (parent / reference).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            self.warnings.append("A referenced module/parameter file is missing or outside the selected source.")
            return None
        return path

    def parameters(self, path, active=None):
        active = set() if active is None else active
        if path in active:
            self.warnings.append("Parameter inheritance is cyclic; relevant values may be unknown.")
            return {}, True
        active.add(path)
        if path.suffix.lower() == ".json":
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            values = data.get("parameters") if isinstance(data, dict) else None
            if not isinstance(values, dict):
                self.warnings.append("Parameter values could not be read as an object; overrides may be unresolved.")
                return {}, True
            return {
                key: value.get("value") if isinstance(value, dict) else None
                for key, value in values.items()
            }, False
        text = path.read_text(encoding="utf-8-sig")
        context, _ = declarations(text)
        inherited, uncertain = {}, False
        stream = tokens(text)
        for index, token in enumerate(stream[:-1]):
            if token == "extends":
                reference = unquote(stream[index + 1])
                parent = self.path(path.parent, reference) if reference else None
                if parent:
                    inherited, uncertain = self.parameters(parent, active)
                else:
                    uncertain = True
        for key, value in inherited.items():
            context.setdefault(key, value)
        return context, uncertain

    def read(self, entrypoint, parameters=None, location_parameter="location"):
        path = self.path(self.root, entrypoint)
        if not path:
            raise ValueError("Select an existing entry-point file inside the source.")
        parameter_path = self.path(self.root, parameters) if parameters else None
        if parameters and parameter_path is None:
            raise ValueError("The selected parameter file is missing or outside the source.")
        supplied, uncertain = self.parameters(parameter_path) if parameter_path else ({}, False)
        region_source = "parameterFile" if location_parameter in supplied else "templateDefault"
        region = self.visit(path, supplied, uncertain, location_parameter)
        if not isinstance(region, str) or not re.fullmatch(r"[a-z][a-z0-9]{0,62}", region):
            region = None
            region_source = "unresolved"
        unique = {}
        for item in self.services:
            key = tuple(item[field] for field in ("service", "sku", "skuTier", "size", "location", "source", "kind", "platform", "zoneRedundant"))
            unique[key] = item
        return {
            "services": list(unique.values()), "warnings": self.warnings,
            "region": region, "regionSource": region_source,
        }

    def add(self, service, body, source, evaluate, external=False):
        if service.lower().startswith("microsoft.authorization/") or service.lower() == "microsoft.resources/resourcegroups":
            return
        if not isinstance(body, dict):
            body = {}
        location = evaluate(body.get("location"))
        properties = evaluate(body.get("properties"))
        properties_unresolved = "properties" in body and not isinstance(properties, dict)
        properties = properties if isinstance(properties, dict) else {}
        kind = evaluate(body.get("kind"))
        platform = None
        zone_redundant = None
        if service.lower() == "microsoft.web/serverfarms":
            zone_redundant = evaluate(properties.get("zoneRedundant")) if "zoneRedundant" in properties else None if external else False
            if properties_unresolved or not isinstance(zone_redundant, bool):
                zone_redundant = None
            reserved = evaluate(properties.get("reserved"))
            hyperv = evaluate(properties.get("hyperV", properties.get("isXenon")))
            unresolved = (
                properties_unresolved
                or ("kind" in body and not isinstance(kind, str))
                or ("reserved" in properties and not isinstance(reserved, bool))
                or (("hyperV" in properties or "isXenon" in properties) and not isinstance(hyperv, bool))
            )
            kinds = {part.strip().lower() for part in kind.split(",")} if isinstance(kind, str) else set()
            linux = reserved is True or "linux" in kinds
            container = hyperv is True or "windowscontainer" in kinds
            if not unresolved and not (linux and container):
                if container:
                    platform = "windows-container"
                elif linux:
                    platform = "linux"
                elif not external:
                    platform = "windows"
        raw_sku = body.get("sku", body.get("skuName", properties.get("sku")))
        if raw_sku is None:
            aliases = {
                "microsoft.containerregistry/registries": "acrSku",
                "microsoft.network/natgateways": "natGatewaySku",
                "microsoft.network/azurefirewalls": "azureSkuTier",
            }
            raw_sku = body.get(aliases.get(service.lower(), ""), body.get("tier"))
        sku = evaluate(raw_sku)
        raw_tier = body.get("skuTier")
        tier = evaluate(raw_tier)
        if isinstance(sku, dict):
            raw_tier = sku.get("tier", raw_tier)
            tier = evaluate(raw_tier)
            sku = evaluate(sku.get("name", sku.get("tier")))
        sizes = []
        unknown_size = False

        def find_sizes(obj):
            nonlocal unknown_size
            obj = evaluate(obj)
            if isinstance(obj, list):
                for element in obj:
                    find_sizes(element)
            elif isinstance(obj, dict):
                for key, value in obj.items():
                    if key in {"vmSize", "virtualMachineSize"} or (key == "size" and "compute/" in service.lower()):
                        size = evaluate(value)
                        if isinstance(size, str):
                            sizes.append(size)
                        else:
                            unknown_size = True
                    elif key in SIZE_CONTAINERS:
                        find_sizes(value)

        find_sizes(body)
        if not sizes and service.lower() in {
            "microsoft.compute/virtualmachines", "microsoft.compute/virtualmachinescalesets",
            "microsoft.containerservice/managedclusters", "microsoft.containerservice/managedclusters/agentpools",
        }:
            unknown_size = True
        notes = []
        if external:
            notes.append("External module internals/defaults are not expanded; only declared inputs are checked.")
        if "kind" in body and not isinstance(kind, str):
            notes.append("The resource kind expression is unresolved.")
        if raw_sku is not None and not isinstance(sku, str):
            notes.append("The SKU expression is unresolved.")
        if raw_tier is not None and not isinstance(tier, str):
            notes.append("The SKU tier expression is unresolved.")
        if unknown_size:
            notes.append("A compute size expression is unresolved.")
        if not isinstance(location, str):
            notes.append("Configured location is unresolved; comparison uses the selected target region.")
        if unknown_size:
            sizes.append(None)
        for size in dict.fromkeys(sizes or [None]):
            self.services.append({
                "service": service, "sku": sku if isinstance(sku, str) else None,
                "skuTier": tier if isinstance(tier, str) else None,
                "size": size, "location": location if isinstance(location, str) else None,
                "kind": kind if isinstance(kind, str) else None, "platform": platform,
                "zoneRedundant": zone_redundant,
                "source": source, "notes": notes,
            })

    def visit(self, path, supplied, uncertain=False, location_parameter="location"):
        if path in self.active or len(self.active) >= 32:
            self.warnings.append("A recursive or deeply nested module was not expanded.")
            return None
        self.active.add(path)
        try:
            if path.suffix.lower() == ".json":
                return self.visit_arm(json.loads(path.read_text(encoding="utf-8-sig")), supplied, str(path.relative_to(self.root)), location_parameter)
            context, blocks = declarations(path.read_text(encoding="utf-8-sig"), supplied)
            if uncertain:
                for key in context:
                    context[key] = supplied.get(key)
            for kind, name, reference, expression in blocks:
                bodies = resolve(expression)
                bodies = bodies if isinstance(bodies, list) else [expression]
                for raw_body in bodies:
                    body = resolve(raw_body)
                    if not isinstance(body, dict):
                        # Conditions/unsupported expressions are not evaluated.
                        self.warnings.append(f"{path.name}:{name}: resource/module body could not be inventoried.")
                        continue
                    source = f"{path.relative_to(self.root).as_posix()}:{name}"
                    if kind == "resource":
                        self.add(reference.split("@")[0], body, source, resolve)
                    else:
                        params = resolve(body.get("params"))
                        params = params if isinstance(params, dict) else {}
                        if not reference.startswith(("br:", "br/", "ts:", "ts/")):
                            child = self.path(path.parent, reference)
                            if child:
                                self.visit(child, params)
                        else:
                            match = re.search(r"avm/res/([^:]+):", reference)
                            service = AVM_TYPES.get(match[1]) if match else None
                            if not service:
                                service = "module:" + reference
                                self.warnings.append(f"{source}: external module service is unknown.")
                            self.add(service, params, source, resolve, external=True)
            return resolve(context.get(location_parameter))
        finally:
            self.active.remove(path)

    def visit_arm(self, document, supplied, source, location_parameter="location", parent_type=""):
        if not isinstance(document, dict):
            raise ValueError("The selected ARM file has no readable template object.")
        definitions = document.get("parameters")
        definitions = definitions if isinstance(definitions, dict) else {}
        context = {
            key: value.get("defaultValue") for key, value in definitions.items()
            if isinstance(value, dict)
        }
        context.update(supplied)
        variables = document.get("variables")
        variables = variables if isinstance(variables, dict) else {}

        def evaluate(value):
            return arm_resolve(value, context, variables)

        resources = document.get("resources", [])
        if not isinstance(resources, (list, dict)):
            self.warnings.append(f"{source}: resource declarations could not be inventoried.")
            return evaluate(context.get(location_parameter))
        for resource in resources.values() if isinstance(resources, dict) else resources:
            if not isinstance(resource, dict):
                self.warnings.append(f"{source}: unsupported resource declaration.")
                continue
            service = resource.get("type")
            if not isinstance(service, str):
                self.warnings.append(f"{source}: unresolved service type.")
                continue
            if parent_type and not service.lower().startswith("microsoft."):
                service = parent_type + "/" + service
            if service.lower() == "microsoft.resources/deployments":
                properties = resource.get("properties")
                properties = properties if isinstance(properties, dict) else {}
                if isinstance(properties.get("template"), dict):
                    parameters = properties.get("parameters")
                    parameters = parameters if isinstance(parameters, dict) else {}
                    incoming = {key: evaluate(value.get("value")) for key, value in parameters.items() if isinstance(value, dict)}
                    self.visit_arm(properties["template"], incoming, source + "/module")
                else:
                    self.warnings.append(f"{source}: linked template was not fetched.")
            else:
                self.add(service, resource, source, evaluate)
            if resource.get("resources"):
                self.visit_arm({"resources": resource["resources"], "variables": variables}, context, source, parent_type=service)
        return evaluate(context.get(location_parameter))
