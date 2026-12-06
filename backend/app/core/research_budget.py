"""Frozen v1 research budgets. Keep this module dependency-free for offline recovery."""


def default_attempts(operation, parameters):
    if operation == "reference_enrichment":
        per_item = 16 if parameters.get("include_review_impact") else 12
        return min(len(parameters["asins"]) * per_item, 50)
    if operation == "restrictions":
        return len(parameters["asins"]) + 2
    return 12
