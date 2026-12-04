"""Dispatch refusal hints without importing the execution store."""
import json


def dispatch_recovery_error(document, candidates, scope):
    item_ids = {candidate["item_id"] for candidate in candidates}
    for lease in document["leases"].values():
        if (lease["scope"] == scope and lease["item_id"] in item_ids
                and (lease.get("terminal") or {}).get("reason") == "main_takeover"):
            recovery = {"event": "main_takeover_release", "lease_id": lease["id"],
                        "expected_version": document["version"],
                        "reason": "Return unfinished main takeover to fork dispatch"}
            return ("no eligible candidate: item held by main takeover; return it to fork dispatch "
                    "with work_parallel_event " + json.dumps(recovery))
    return ("no eligible candidate; read work_status for item/ancestor waits and approval, "
            "and work_parallel_status for existing leases")
