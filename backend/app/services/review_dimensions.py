"""Evidence-linked reading of a single ASIN's official Customer Feedback snapshot."""

from collections import defaultdict


def review_dimensions(review, rows):
    current = [row for row in rows if not row["historical"]]
    groups = defaultdict(dict)
    for row in current:
        groups[" ".join(row["topic"].casefold().split())][row["sentiment"]] = row

    def topic_note(row):
        count = row["mentions"]
        sign = "正向" if row["sentiment"] == "positive" else "负向"
        return f"{row['label']} · {sign}" + (f"提及 {count:g} 次" if count is not None else "提及量待核对")

    def source(item):
        return {"id": item["evidence_id"], "topic": item["topic"], "at": item["observed_at"],
                "scope": item["entity_id"], "period": item.get("report_period") or [],
                "sentiment": item.get("sentiment"), "index": item.get("index"), "endpoint": item.get("endpoint")}

    def entry(text, *items):
        return {"text": text, "sources": [source(item) for item in items]}

    def dim(title, guidance, entries):
        return {"title": title, "guidance": guidance, "entries": entries}

    ordered = sorted(current, key=lambda row: -(row["mentions"] or 0))
    recurring = [entry(topic_note(row), row["sources"][0]) for row in ordered if (row["mentions"] or 0) > 2]
    mixed = [entry(f"{topic_note(pair['positive'])}；{topic_note(pair['negative'])}",
                   pair["positive"]["sources"][0], pair["negative"]["sources"][0])
             for pair in groups.values() if "negative" in pair and "positive" in pair]
    limited = [entry(topic_note(row), row["sources"][0]) for row in ordered if row["sentiment"] == "negative"
               and (row["mentions"] or 0) <= 2]
    changes = []
    for row in ordered:
        trend = row.get("trend")
        if not trend or len(trend["points"]) < 2:
            continue
        first, last = trend["points"][0], trend["points"][-1]
        if first["end"] >= last["start"]:
            continue
        sign = "正向" if row["sentiment"] == "positive" else "负向"
        changes.append(entry(f"{row['label']}（{sign}）· {first['start']} 至 {first['end']} 为 {first['value']:g}%，"
                             f"{last['start']} 至 {last['end']} 为 {last['value']:g}%",
                             dict(trend, topic=row["topic"], entity_id=review["asin"], endpoint="item_review_trends")))
    returns = [entry(item["topic"], item) for item in review["topics"]
               if item["collection"] == "return_topics" and item["entity_type"] == "browse_node" and not item["historical"]]
    return [
        dim("卖点与痛点", "按当前商品的提及次数排列。先核对买家反复提到的体验，再结合评分影响看优先级。", recurring),
        dim("同一主题的正负分歧", "同名主题同时出现正负反馈。打开两份依据核对口径，原因仍需评论原文或验样。", mixed),
        dim("低频问题与验样", "少量提及和缺少提及量的负向主题适合作为样品观察项。", limited),
        dim("主题随时间的变化", "对照最早与最近返回的两个互不重叠观察期。指标为该主题的出现占比。", changes),
        dim("类目退货背景", "用于补充验样清单。每条记录的适用范围为对应类目节点。", returns),
        dim("使用情境、购买动机与体验过程", "当前官方主题不足以定位使用者、具体场景或问题发生阶段。可在云端深度分析中选用有权发送的评论文本逐条核对。", []),
    ]
