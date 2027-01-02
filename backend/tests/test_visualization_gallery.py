from tests.test_natural_analytics import upload
import pytest


@pytest.mark.parametrize("columns,records", [
    ("category,revenue", "Shoes,15;Bags,45;Shoes,75;Bags,25"),
    ("department,salary", "Sales,50;IT,75;Sales,60;IT,85"),
    ("occupation,premium", "retired,15;student,18;retired,20;student,16"),
    ("expense_type,amount", "Fuel,-23;Food,-10;Fuel,-8;Food,3"),
    ("product,quantity,discount", "A,3,0;B,8,2;A,9,3;B,4,1"),
    ("Year,value", "2020,51;2021,37;2022,43;2023,77"),
    ("group,reading", "A,7;B,;A,9;B,13"),
    ("product_code,price", ";".join(f"item{i},{15+i%8}" for i in range(100))),
    ("label,measurement", "A,12;B,unknown;A,15;B,9"),
    ("label,value", "A,1"),
])
def test_gallery_across_uploads(client,columns,records):
    url = upload(client,(columns+"\n"+records.replace(";","\n")).encode()).removesuffix("/analytics")+"/visualizations"
    listing = client.get(url).json()
    assert listing["version"] == 1
    cards = listing["candidates"]
    assert not any(card["plan"].get("visualization") == "pairwise" for card in cards)
    if records == "A,1":
        assert not cards
        return
    assert cards
    for card in cards:
        result = client.post(url+"/1/render",json=card["plan"])
        assert result.status_code == 200,(card,result.text)
        snapshot = result.json()
        assert snapshot["description"] and snapshot["explanation"]
        assert snapshot["version"] == 1 and snapshot["matched_rows"] == records.count(";")+1


def test_automatic_chart_mix_for_wide_numeric_data(client):
    data = "Outcome,Age,Glucose,BMI,Visits,Score,Hours,Income,Cost\n" + "".join(
        f"{int(i >= 8)},{20+i},{90+i*2},{18+i},{i%4},{100-i},{i%5},{i*20},{i*3}\n" for i in range(12))
    url = upload(client, data.encode()).removesuffix("/analytics") + "/visualizations"
    cards = client.get(url).json()["candidates"]
    charts = {}
    for card in cards[:4]:
        response = client.post(url + "/1/render", json=card["plan"])
        assert response.status_code == 200, response.text
        chart = response.json()
        charts[chart["figure"]["kind"]] = chart
    assert {"pie", "box", "correlation_heatmap"} <= set(charts)
    assert sorted(charts["pie"]["figure"]["data"][0]["values"]) == [4, 8]
    assert "66.7%" in charts["pie"]["explanation"]
    assert charts["box"]["figure"]["data"][0]["median"] == [23.5, 29.5]
    assert "23.5" in charts["box"]["explanation"]
    matrix = charts["correlation_heatmap"]["figure"]["data"][0]
    assert len(matrix["x"]) == 6
    assert matrix["z"][matrix["y"].index("Age")][matrix["x"].index("Glucose")] == pytest.approx(1)


def test_verified_gallery_customization_and_bookmarks(client):
    data = b"Region,Revenue,Units\nEast,10,2\nWest,20,4\nEast,30,5\nWest,40,8\nEast,50,9\nWest,60,12\n"
    url = upload(client, data).removesuffix("/analytics") + "/visualizations"
    listing = client.get(url).json()
    version = listing["version"]
    candidate = next(c for c in listing["candidates"] if c["title"] == "Median Revenue by Region")
    endpoint = f"{url}/{version}/render"
    result = client.post(endpoint, json=candidate["plan"])
    assert result.status_code == 200, result.text
    snapshot = result.json()
    assert {r["groups"][0]: r["value"] for r in snapshot["rows"]} == {"East": 30, "West": 40}
    assert "median Revenue ranges from 30 in East to 40 in West" in snapshot["explanation"]
    plan = {**candidate["plan"], "aggregation": "sum", "filters": [{"column":"Region","operator":"eq","value":"East"}]}
    edited = client.post(endpoint, json=plan).json()
    assert edited["key"] != snapshot["key"]
    assert edited["rows"][0]["value"] == 90
    bookmark = client.post(f"{url}/{version}/save", json={"title":"Eastern sales","key":edited["key"]})
    assert bookmark.status_code == 201
    reopened = client.get(f"{url}/saved/{bookmark.json()['id']}").json()
    assert reopened["snapshot"] == edited
    assert client.post(f"{url}/{version + 1}/render", json=plan).status_code == 409
    preview = client.get(url.removesuffix("/visualizations")+"/preview",params={"search":"west","limit":1,"offset":1}).json()
    assert preview["total_rows"] == 3
    assert preview["data"][0]["Revenue"] == 40


@pytest.mark.parametrize("kind", ["density","ecdf","violin","pairwise","bubble","map","grouped_bar","stacked_bar","percent_stacked_bar","treemap","waterfall","funnel"])
def test_gallery_plot_contract(client, kind):
    csv = b"Stage,Region,Revenue,Cost,Units,Latitude,Longitude\n1 Start,East,10,6,2,18,73\n1 Start,West,20,7,3,19,72\n2 Paid,East,30,10,4,18,74\n1 Start,West,40,12,5,20,73\n2 Paid,East,50,15,6,19,74\n2 Paid,West,60,18,7,18,72\n"
    url = upload(client,csv).removesuffix("/analytics") + "/visualizations/1/render"
    plan = dict(visualization=kind,operation="distribution",metric="Revenue")
    if kind in {"map","pairwise","bubble"}:
        plan.update(operation="points",metric="",correlation_columns=["Latitude","Longitude"] if kind=="map" else ["Revenue","Cost","Units"])
    if kind in {"grouped_bar","stacked_bar","percent_stacked_bar","treemap","waterfall","funnel"}:
        plan.update(operation="group_aggregate",metric="",aggregation="count_rows",group_by=["Stage","Region"] if "bar" in kind else ["Stage"])
        if kind=="waterfall":
            plan.update(aggregation="sum",metric="Revenue")
    response = client.post(url,json=plan)
    assert response.status_code == 200,response.text
    snapshot = response.json()
    assert snapshot["figure"]["kind"] == kind
    assert snapshot["matched_rows"] == 6
    if kind == "percent_stacked_bar":
        traces = snapshot["figure"]["data"]
        assert [sum(values) for values in zip(*(trace["y"] for trace in traces))] == pytest.approx([100,100])
    if kind == "ecdf":
        assert snapshot["figure"]["data"][0]["y"][-1] == 1
