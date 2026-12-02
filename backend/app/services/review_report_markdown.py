"""Export the frozen review report and its evidence in Markdown."""

from html import escape
import re

from app.services.review_report_analysis import SECTIONS


def _text(value):
    value = escape(str(value or ""), quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+.!|~])", r"\\\1", value).replace("\r", " ").replace("\n", " ")


def render_markdown(report):
    stats, analysis = report["sample_statistics"], report["analysis"]
    subject = report["subject"]
    lines = ["# ProductScout 评论研究报告", "",
             f"**当前商品**　{subject['asin']} · Amazon 美国站",
             f"**归档**　{report['id']} · {report['created_at']} · {_text(report['model'])}",
             f"**样本**　原始 {report['received']} · 去重 {report['duplicates']} · 拒收 {report['rejected_count']} · "
             f"有效 {report['total']} · 已分析 {report['analyzed']}／{report['total']}",
             f"**状态**　{'完整' if report['status'] == 'succeeded' else '部分完成'}",
             "**口径**　用户提供的评论样本；商品 ASIN 为页面绑定对象，报告按文件中的来源字段计算覆盖范围。",
             "**观察期**　" + (" 至 ".join(stats["dates"]) or "未提供"),
             "**研究问题**　" + (_text(report["question"]) or "未指定"), ""]
    for key, title in (("asins", "评论 ASIN"), ("parents", "父 ASIN"), ("variants", "评论变体")):
        spread = stats[key]
        summary = "、".join(f"{_text(item['label'])} {item['count']}" for item in spread["values"]) or "未提供"
        lines.append(f"- {title}　{summary} · 未知 {spread['unknown']}")
    for key, title in (("verified", "已验证购买"), ("image", "图评"), ("video", "视频")):
        item = stats[key]
        lines.append(f"- {title}　" + (f"{item['count']}／{item['known']} 已知" if item["known"] else "未提供"))
    lines.extend(["", "## 样本与评价分布", "",
                  f"有星级的有效样本 {stats['rated']}／{report['total']} 条。",
                  "", "| 星级 | 评论数 |", "| --- | ---: |"])
    lines.extend(f"| {row['stars']} ★ | {row['count']} |" for row in stats["stars"])
    lines.extend(["", "文本情绪按已分析样本统计。"])
    lines.extend(f"- {row['label']}　{row['count']}" for row in analysis["tones"])
    for key, title in (("themes", "评价主题"), ("points", "正负反馈"), ("stages", "用户旅程")):
        lines.extend(["", f"### {title}", "", f"同一评论可进入多个类别。占比以 {report['analyzed']} 条已分析样本为分母。", "",
                      "| 维度 | 条数 | 样本占比 | 正向／负向 | 低／中／高星 | 均星 |",
                      "| --- | ---: | ---: | ---: | ---: | ---: |"])
        for row in analysis[key]:
            tones = f"{len(row['positive'])}／{len(row['negative'])}" if "positive" in row else "—"
            lines.append(f"| {_text(row['label'])} | {row['count']} | {row['pct']}% | {tones} | "
                         f"{'／'.join(map(str, row['stars']))} | {row['average'] if row['average'] is not None else '—'} |")
    lines.extend(["", "## 深度洞察"])
    for section, label in SECTIONS.items():
        lines.extend(["", f"### {label}", ""])
        findings = [item for item in report["findings"] if item["section"] == section]
        if not findings:
            lines.append("暂无可引用的分析结论。")
        for item in findings:
            lines.extend([f"#### {_text(item['title'])}", "", _text(item["observation"]), ""])
            if item["hypothesis"]:
                lines.append(f"- 待验证解释　{_text(item['hypothesis'])}")
            if item["action"]:
                lines.append(f"- 下一步　{_text(item['action'])}")
            lines.append("- 支持　" + "、".join(item["support"]))
            if item["counter"]:
                lines.append("- 反例　" + "、".join(item["counter"]))
            lines.append("")
    lines.extend(["", "## 原文证据", "", "正文为发送预览中确认的文本，常见标识已遮盖。"])
    for row in report["samples"]:
        meta = " · ".join(str(row[key]) for key in ("date", "asin", "variant") if row[key])
        if row["rating"] is not None:
            meta = f"{row['rating']} ★" + (" · " + meta if meta else "")
        lines.extend(["", f"### {row['id']}" + (f" · {_text(meta)}" if meta else ""), f"> {_text(row['text'])}"])
        annotation = analysis["excerpts"].get(row["id"])
        if annotation:
            lines.extend(f"- {_text(tag['point'])}　{_text(tag['quote'])}" for tag in annotation["tags"])
            if annotation["context_quote"]:
                lines.append("- 情境　" + _text(annotation["context_quote"]))
            if annotation["stage_quote"]:
                lines.append("- 阶段　" + _text(annotation["stage_quote"]))
    return "\n".join(lines) + "\n"
