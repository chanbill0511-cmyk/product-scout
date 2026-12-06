from app.services.amazon_keyword_monitor import MONITOR_SCOPES, scope_options, weekly_seed
from app.services.amazon_report_taxonomy import official_nodes


def test_weekly_previews_are_specific_and_do_not_mutate_taxonomy():
    nodes = official_nodes()
    options = {x["id"]: x for x in scope_options(nodes)}
    assert all(options[key]["search_term"] == weekly_seed(key) for key in MONITOR_SCOPES)
    assert weekly_seed("under_desk_cable_management") == "under desk cable management"
    assert weekly_seed("desk_cable_management") == "desk cable management"
    assert weekly_seed("storage_organization") == weekly_seed("amazon:electronics") == ""
    assert not options["amazon:electronics"].get("search_term")
    assert all(x["search_term"] == x["en"].lower() for x in options.values() if x["kind"] == "niche")
    assert all("search_term" not in node for node in nodes.values())
