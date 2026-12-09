from datetime import datetime, timezone
from copy import deepcopy
import httpx
import pytest
from app.main import app
from app.api.v1 import search_observations as api
from app.services.amazon_search_observation import parse_page
from app.services.amazon_comparable import attributes, comparison_issues, guard_benchmark
from app.services.market_opportunity_service import MarketOpportunityStore, OpportunityError
from app.services.opportunity_concept_analysis import build_concept_benchmark, comparable_concept_asins
from app.services.opportunity_profit_screen import calculate_profit_screen, active_profit_screen, screen_context

URL = "https://www.amazon.com/s?k=spice+rack"
PATH = "/api/v1/keyword-research/search-observations"


def card(asin, title, ad="", amount="1K+"):
    return f'''<div data-asin="{asin}" data-component-type="s-search-result" class="s-result-item">
    <img class="s-image" src="https://m.media-amazon.com/images/I/fixture.jpg">
    <span class="s-brand-name">Kitchen</span><span>{ad}</span>
    <h2><a><span>{title}</span></a></h2>
    <span class="a-price a-text-price"><span class="a-offscreen">$34.52</span></span>
    <span class="a-price"><span class="a-offscreen">$19.50</span></span>
    <span aria-label="4.6 out of 5 stars"></span><a aria-label="51 ratings"></a>
    <span>{amount} bought in past month</span><script>Sponsored 12 ratings</script></div>'''


RAW = ('<html><input id="twotabsearchtextbox" value="spice rack">' +
       card("B000000001","Bamboo drawer spice rack 10 cm 2 pack") +
       card("B000000002","Pine wood wall mount spice rack 20 cm 3 pack","Sponsored") +
       '<div hidden>'+card("B000000003","hidden")+'</div></html>').encode()


def test_results_extract_only_page_evidence_and_reject_mismatched_scope():
    first, second = parse_page(RAW, "spice rack", URL)
    assert first["rating"] == 4.6 and first["review_count"] == 51 and first["price_usd"] == 19.5
    assert first["main_image_url"].startswith("https://m.media-amazon.com/") and first["brand"] == "Kitchen"
    assert first["badge_label"] == "1K+" and first["badge_lower_bound"] == 1000
    assert first["low_review_signal"] and not first["is_demand_evidence"] and not first["is_scoring_eligible"]
    assert not any(k in first for k in ["search_volume", "units_sold", "monthly_sales"])
    assert second["sponsored"] and not second["low_review_signal"] and second["position"] == 2
    assert first["group"] != second["group"]
    for url, raw in [(URL.replace(".com",".ca"),RAW),(URL.replace(".com",".com.invalid"),RAW),
                     (URL,RAW.replace(b"spice rack", b"unrelated")), (URL,b"<html>captcha</html>")]:
        with pytest.raises(ValueError):
            parse_page(raw, "spice rack", url)


def test_currency_and_unknown_reviews_do_not_create_signals():
    first = parse_page(RAW.replace(b"$19.50",b"R$19.50").replace(b"51 ratings",b"").replace(
        b"m.media-amazon.com",b"amazon.com.example.net"), "spice rack", URL)[0]
    assert first["price_usd"] is None and first["review_count"] is None
    assert not first["main_image_url"] and not first["low_review_signal"]


@pytest.mark.parametrize("title,field", [("Silicone tray","材质"),("Wall mounted","形态"),("3 pack","套装件数"),("9 inch","尺寸")])
def test_known_conflicts_exclude_cross_group_prices(title,field):
    version = {"name":"竹制抽屉收纳架 10cm", "sales_unit":{"units_per_sale":2}}
    assert field in comparison_issues(version, [{"asin":"B000000001","title":title}])[0]
    assert not comparison_issues(version,[{"asin":"B000000001","title":"Bamboo drawer organizer 100mm 2-pack"}])
    assert attributes("10 inch")["size"] == attributes("25.4cm")["size"]


async def test_real_upload_archive_replay_attach_and_comparable_gate(tmp_path,monkeypatch):
    store = MarketOpportunityStore(tmp_path/"selection.sqlite3")
    monkeypatch.setattr(api,"market_opportunity_store",store)
    item = store.create({"keyword":"spice rack"},request_id="create")["opportunity"]
    data = dict(keyword="spice rack",source_url=URL,captured_at="2025-01-01T00:00:00Z")
    files = {"file":("page.html", RAW, "text/html")}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
        response=await c.post(PATH, data=data,files=files)
        assert response.status_code == 200,response.text
        page = response.json()["data"]
        path = PATH+"/"+page["snapshot_id"]
        replay=(await c.post(PATH,data={**data,"captured_at":"2025-02-01T00:00:00Z"},files=files)).json()["data"]
        assert replay["reused"] and replay["captured_at"] == page["captured_at"]
        assert (await c.get(PATH,params={"keyword":"spice rack"})).json()["data"][0]["signals"] == 1
        assert (await c.get(path)).json()["data"]["products"] == page["products"]
        raw=await c.get(path+"/raw")
        assert raw.content == RAW and "attachment" in raw.headers["content-disposition"]
        request = {"opportunity_id":item["opportunity_id"],"request_id":"attach","positions":[1,2]}
        assert (await c.post(path+"/references",json=request,headers={"If-Match":"9"})).status_code == 409
        response = await c.post(path+"/references",json=request,headers={"If-Match":"1"})
        assert response.status_code == 200, response.text
    value = store.get(item["opportunity_id"])
    assert not value["demand_evidence"] and not value["research_results"]
    refs=[r["reference_id"] for r in value["references"]]
    payload={"name":"竹制抽屉调料架","variant":{"name":"10 cm"},"sales_unit":{"label":"一套","units_per_sale":2},
             "reference_ids":refs,"comparable_reference_ids":refs,"differentiation":"可拆洗"}
    with pytest.raises(OpportunityError,match="核价"):
        store.add_concept(item["opportunity_id"],payload,request_id="bad",expected_revision=2)
    updated=store.add_concept(item["opportunity_id"],{**payload,"comparable_reference_ids":refs[:1]},
                              request_id="good",expected_revision=2)["opportunity"]
    from test_opportunity_backup_integration import backup_module
    verifier = backup_module()
    backup = tmp_path / "observations-backup.sqlite3"
    verifier.create_backup(store.db.path, backup)
    restored = tmp_path / "restored.sqlite3"
    assert verifier.restore_backup(backup, restored)["namespace_counts"]["amazon_search_observations"] == 1
    import sqlite3
    with sqlite3.connect(restored) as conn:
        conn.execute("UPDATE documents SET payload='{}' WHERE namespace='amazon_search_observation_html'")
    with pytest.raises(verifier.BackupError, match="Invalid search observation archive"):
        verifier.inspect_database(restored)
    version=updated["concepts"][0]["versions"][0]
    bench=build_concept_benchmark(updated,version)
    assert bench["search_page_observations"][0]["price_usd"] == 19.5 and not bench["prices"][0].get("price_min_usd")
    with pytest.raises(OpportunityError,match="跨组"):
        guard_benchmark(version,updated,updated["references"][1])
    updated["references"][0]["title"]="Pine wood wall mount spice rack"
    assert not comparable_concept_asins(updated,version,updated["research_scope"])
    context,_ = screen_context(updated,version["version_id"])
    updated["profit_screens"]={version["version_id"]:dict(context=context,at=datetime.now(timezone.utc).isoformat(),benchmark=bench)}
    assert active_profit_screen(updated,version["version_id"])["stale"]
    with pytest.raises(OpportunityError,match="跨组"):
        calculate_profit_screen(updated,dict(selling_price=25,purchase=3,shipping=1,weight_lb=1,
            size_tier="standard_small",units=50,advertising_rate=.1),context,version)


@pytest.mark.asyncio
async def test_user_capture_and_challenge_do_not_mix_with_sales(tmp_path,monkeypatch):
    from app.services import search_browser
    store=MarketOpportunityStore(tmp_path/"capture.sqlite3")
    monkeypatch.setattr(api,"market_opportunity_store",store)
    async def capture(keyword):
        return RAW,URL,datetime.now(timezone.utc)
    monkeypatch.setattr(search_browser,"collect_cards",capture)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
        r=await c.post(PATH+"/capture",params=dict(keyword="spice rack"))
        assert r.status_code==200
        page=r.json()["data"]
        assert page["source_type"]=="CHROME_CARDS" and not any(p["is_scoring_eligible"] for p in page["products"])
        async def captcha(keyword):
            raise ValueError("Amazon 要求验证")
        monkeypatch.setattr(search_browser,"collect_cards",captcha)
        assert (await c.post(PATH+"/capture",params=dict(keyword="spice rack"))).status_code==422
        assert len((await c.get(PATH,params=dict(keyword="spice rack"))).json()["data"])==1


def test_sewing_roller_material_and_board_accessory_count():
    from app.services.amazon_comparable import grouping
    assert attributes("SAVINA Quilting Seam Roller, Wooden Pressing Roller")["material"] == ["木质"]
    assert "木质" not in attributes("plastic wood-look roller")["material"]
    assert not comparison_issues({"name":"木质压缝滚轮"}, [{"asin":"B0BWMDP1GJ","title":"pine wood seam roller"}])
    board = attributes('11.8" Crochet Blocking Board with 16 Pins/Pegs')
    assert board["bundle"] == [] and board["pegs"] == ["16根定型针"]
    assert "16根定型针" in grouping(board)
    assert attributes("30 Pcs Knitting Needle Point Protectors")["pegs"] == []
    assert grouping({k:v for k,v in board.items() if k!="pegs"})
