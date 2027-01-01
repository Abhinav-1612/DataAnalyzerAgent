from tests.test_natural_analytics import ask, upload


def test_conversational_exploration(client):
    url = upload(client, b"Age,Glucose,Outcome,Team\n20,80,0,A\n30,90,0,B\n40,120,1,A\n50,130,1,B\n")
    overview = ask(client, url, "what this data about")
    assert "4 rows" in overview["answer"] and "Glucose" in overview["answer"]

    def follow(question):
        result = ask(client, url, question, conversation_id=overview["conversation_id"])
        assert result["status"] == "completed", (question, result["answer"])
        return result

    assert follow("make graph on it")["chart"]
    for question in ("explain the age col", "age", "What are the median and range of Age?"):
        result = follow(question)
        assert "median of 35" in result["answer"]
        assert result["chart"]["kind"] == "histogram"
    result = follow("How are Glucose and Outcome associated in the observed records?")
    assert result["chart"] and result["validation"]["passed"]
    if result["plan"]["operation"] == "group_aggregate":
        assert sorted(row["value"] for row in result["results"]) == [85, 125]
    else:
        assert 0.96 < result["results"][0]["correlation"] < 0.98
    assert follow("graph it")["results"] == result["results"]
    filtered = follow("relationship between Glucose and Age for Outcome = 1")
    assert filtered["results"][0]["paired_rows"] == 2


def test_filter_and_metric_memory(client):
    url = upload(client)
    first = ask(client, url, "Average rainfall by country where rainfall >= 40")
    assert first["status"] == "completed", first["answer"]
    for question in ("what about median?", "where Temperature_C > 0", "by Region", "make a graph on it"):
        last = ask(client, url, question, conversation_id=first["conversation_id"])
        assert last["status"] == "completed", (question, last["answer"])
        assert last["plan"]["aggregation"] == "median"
        assert last["plan"]["metric"] == "Rainfall_mm"
    assert last["plan"]["group_by"] == ["Region"]
    assert len(last["plan"]["filters"]) == 2
    trend = ask(client, url, "yearly", conversation_id=first["conversation_id"])
    assert trend["plan"]["operation"] == "time_series" and trend["plan"]["group_by"] == ["Region"]
    assert trend["plan"]["filters"] == last["plan"]["filters"]
    assert ask(client, url, "what about median?")["status"] == "needs_clarification"


def test_all_generated_suggestions(client):
    url = upload(client)
    suggestions = client.get(url.removesuffix("analytics") + "suggested-questions").json()["suggested_questions"]
    assert suggestions
    for item in suggestions:
        result = ask(client, url, item["question"])
        assert result["status"] == "completed", (item["question"], result["answer"])


def test_derived_measure_and_category_switch(client):
    url = upload(client, b"Revenue,Cost,Units,Market\n100,20,5,East\n120,30,6,West\n80,30,2,West\n50,40,4,East\n")
    first = ask(client, url, "total Revenue - Cost by Market for Units at least 4")
    assert first["status"] == "completed", first["answer"]
    assert {row["groups"][0]: row["value"] for row in first["results"]} == {"East": 90, "West": 90}
    second = ask(client, url, "what about East?", conversation_id=first["conversation_id"])
    assert len(second["results"]) == 1 and second["results"][0]["groups"] == ["East"]
    third = ask(client, url, "What about West?", conversation_id=first["conversation_id"])
    assert len(third["results"]) == 1 and third["results"][0]["groups"] == ["West"]
    assert third["results"][0]["value"] == 90
