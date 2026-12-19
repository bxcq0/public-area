# -*- coding: utf-8 -*-
"""无界面自测：Markdown 解析、数据解析、指纹变化、配置读写（用临时目录，不碰真实数据）。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from public_area import agents, config, data, graph, layout, markdown, scaffold, search, theme, tree  # noqa: E402


class MarkdownTests(unittest.TestCase):
    def test_inline_bold_code_link(self):
        toks = markdown.inline_tokens("看 **重点** 和 `a|b`，见 [文档](https://example.com/x)")
        joined = "".join(t for t, _ in toks)
        self.assertEqual(joined, "看 重点 和 a|b，见 文档")
        tags = [t for _, t in toks]
        self.assertIn({"bold"}, tags)
        self.assertIn({"code"}, tags)
        self.assertTrue(any(any(isinstance(x, tuple) and x[0] == "link" for x in tg) for tg in tags))

    def test_code_inside_bold_keeps_both(self):
        toks = markdown.inline_tokens("**用 `0x03` 亮度**")
        tags = [tg for seg, tg in toks if seg == "0x03"][0]
        self.assertIn("bold", tags)
        self.assertIn("code", tags)

    def test_blocks(self):
        md = "# 标题\n\n> 引用一行\n\n- 第一条\n- 第二条继续\n\n1. 甲\n2. 乙\n\n正文段落\n"
        blocks = markdown.parse_blocks(md)
        kinds = [b["type"] for b in blocks]
        self.assertEqual(kinds, ["h", "quote", "ul", "ol", "p"])
        self.assertEqual(blocks[0]["level"], 1)
        self.assertEqual(blocks[2]["items"], ["第一条", "第二条继续"])
        self.assertEqual(blocks[3]["items"], ["甲", "乙"])


    def test_strip_frontmatter(self):
        md = markdown.strip_frontmatter("---\ntype: 协议\nupdated: 2026-12-16\n---\n\n# 标题\n正文\n")
        self.assertEqual(md.strip(), "# 标题\n正文")
        self.assertEqual(markdown.strip_frontmatter("# 没有头\n正文"), "# 没有头\n正文")
        self.assertEqual(markdown.strip_frontmatter("---\n不是头"), "---\n不是头")


class DataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root / "公共区"
        (self.src / "日志").mkdir(parents=True)
        (self.src / "信箱" / "Kai").mkdir(parents=True)
        (self.src / "信箱" / "DSH").mkdir(parents=True)
        (self.src / "已读").mkdir()

        (self.src / "公告板.md").write_text(
            "# 公共区 · 公告板\n\n> 总状态说明\n\n## DSH\n- 最后更新：2026-12-15 14:00\n- 在做：**测试任务**\n\n"
            "## Kai\n- 最后更新：2026-12-15 14:10\n- 在做：写代码\n",
            encoding="utf-8",
        )
        (self.src / "登记表.md").write_text(
            "# 登记表\n\n> 说明文字\n\n| 话题 | 谁在管 | 状态 | 下一步 | 记录在哪 |\n|---|---|---|---|---|\n"
            "| 界面 | Kai · 界面对话 | v0.2 | 推仓库 | `public-area\\` |\n\n## 约定\n- 一行一话题\n",
            encoding="utf-8",
        )
        (self.src / "日志" / "2026-12.md").write_text(
            "# 2026-12\n- 12-15 14:00 DSH：第一条\n- 12-15 14:10 Kai（界面）：第二条 **加粗**\n",
            encoding="utf-8",
        )
        (self.src / "信箱" / "Kai" / "2026-12-15-1428-任务.md").write_text(
            "---\nfrom: DSH\nto: Kai\ntime: 2026-12-15 14:28\nsubject: 任务信\n---\n\n正文一段。\n",
            encoding="utf-8",
        )
        (self.src / "已读" / "2026-12-14-1426-无头.md").write_text(
            "# 无头信\n\n- 时间：2026-12-14 14:26\n- 来源：Kai（毕设线）\n\n正文。\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_looks_like(self):
        self.assertTrue(data.looks_like_public_area(self.src))
        self.assertFalse(data.looks_like_public_area(self.root))

    def test_load_all(self):
        d = data.load(self.src)
        self.assertEqual([s.title for s in d.sections], ["DSH", "Kai"])
        self.assertEqual(d.sections[0].updated, "2026-12-15 14:00")
        self.assertEqual(len(d.topics), 1)
        self.assertEqual(d.topics[0].owner, "Kai · 界面对话")
        self.assertEqual(d.topics[0].next, "推仓库")
        self.assertTrue(any(b["type"] == "h" for b in d.registry_more))

        self.assertEqual(len(d.pending), 1)
        l = d.pending[0]
        self.assertEqual((l.sender, l.receiver, l.subject), ("DSH", "Kai", "任务信"))
        self.assertEqual(l.folder, "Kai")
        self.assertTrue(l.pending)

        self.assertEqual(len(d.read), 1)
        r = d.read[0]
        self.assertEqual(r.sender, "Kai（毕设线）")
        self.assertEqual(r.receiver, "")
        self.assertEqual(r.time, "2026-12-14 14:26")
        self.assertEqual(r.subject, "无头信")

        self.assertEqual(len(d.logs), 1)
        m = d.logs[0]
        self.assertEqual(d.log_count, 2)
        # 日志新的在上
        self.assertEqual(m.entries[0].time, "12-15 14:10")
        self.assertEqual(m.entries[0].who, "Kai（界面）")
        self.assertEqual(m.entries[1].who, "DSH")

    def test_nested_mail_agent_lane_and_legacy(self):
        # 新结构：信箱\<Agent>\<对话线>\信.md，已读\<Agent>\<对话线>\信.md
        (self.src / "信箱" / "WorkBuddy" / "毕设线").mkdir(parents=True)
        (self.src / "信箱" / "WorkBuddy" / "界面线").mkdir(parents=True)
        (self.src / "信箱" / "DeepSeek Harness" / "每日委托").mkdir(parents=True)
        (self.src / "信箱" / "WorkBuddy" / "毕设线" / "2026-12-16-1000-审稿.md").write_text(
            "---\nfrom: DeepSeek Harness\nto: WorkBuddy\ntime: 2026-12-16 10:00\nsubject: 审稿\n---\n\n正文\n",
            encoding="utf-8",
        )
        (self.src / "信箱" / "WorkBuddy" / "界面线" / "2026-12-16-1100-界面.md").write_text(
            "---\nfrom: DeepSeek Harness\nto: WorkBuddy\ntime: 2026-12-16 11:00\nsubject: 界面\n---\n\n正文\n",
            encoding="utf-8",
        )
        (self.src / "信箱" / "DeepSeek Harness" / "每日委托" / "2026-12-16-1200-排单.md").write_text(
            "---\nfrom: WorkBuddy\nto: DeepSeek Harness\ntime: 2026-12-16 12:00\nsubject: 排单\n---\n\n正文\n",
            encoding="utf-8",
        )
        (self.src / "已读" / "WorkBuddy" / "毕设线").mkdir(parents=True)
        (self.src / "已读" / "WorkBuddy" / "毕设线" / "2026-12-15-0900-旧.md").write_text(
            "---\nfrom: DeepSeek Harness\nto: WorkBuddy\ntime: 2026-12-15 09:00\nsubject: 旧\n---\n\n正文\n",
            encoding="utf-8",
        )
        d = data.load(self.src)
        by_file = {l.file: l for l in d.pending}
        # 新结构
        l = by_file["2026-12-16-1000-审稿.md"]
        self.assertEqual((l.box, l.lane, l.folder), ("WorkBuddy", "毕设线", "WorkBuddy"))
        self.assertEqual(l.rel_folder, "信箱\\WorkBuddy\\毕设线")
        self.assertEqual(l.key, "信箱/WorkBuddy/毕设线/2026-12-16-1000-审稿.md")
        self.assertTrue(l.pending)
        self.assertEqual(by_file["2026-12-16-1100-界面.md"].lane, "界面线")
        self.assertEqual(by_file["2026-12-16-1200-排单.md"].box, "DeepSeek Harness")
        # 旧平铺结构照样认
        old = by_file["2026-12-15-1428-任务.md"]
        self.assertEqual((old.box, old.lane, old.folder), ("Kai", "", "Kai"))
        self.assertEqual(old.rel_folder, "信箱\\Kai")
        # 已读：新分层 + 旧平铺
        r_by_file = {l.file: l for l in d.read}
        rn = r_by_file["2026-12-15-0900-旧.md"]
        self.assertEqual((rn.box, rn.lane, rn.archived, rn.pending), ("WorkBuddy", "毕设线", True, False))
        self.assertEqual(rn.rel_folder, "已读\\WorkBuddy\\毕设线")
        self.assertEqual(rn.folder, "已读")
        self.assertEqual(rn.key, "已读/WorkBuddy/毕设线/2026-12-15-0900-旧.md")
        rl = r_by_file["2026-12-14-1426-无头.md"]
        self.assertEqual((rl.box, rl.lane, rl.archived), ("", "", True))
        self.assertEqual(rl.rel_folder, "已读")
        # 信箱目录树（含空的对话线文件夹）
        self.assertIn(("WorkBuddy", ["毕设线", "界面线"]), d.mail_boxes)
        self.assertIn(("DeepSeek Harness", ["每日委托"]), d.mail_boxes)
        # 新分层里的新信也改变指纹
        s1 = data.signature(self.src)
        (self.src / "信箱" / "WorkBuddy" / "毕设线" / "2026-12-16-1300-追.md").write_text(
            "---\nfrom: DeepSeek Harness\nto: WorkBuddy\ntime: 2026-12-16 13:00\nsubject: 追\n---\n\n正文\n",
            encoding="utf-8",
        )
        s2 = data.signature(self.src)
        self.assertNotEqual(s1, s2)

    def test_signature_changes_with_file(self):
        s1 = data.signature(self.src)
        p = self.src / "公告板.md"
        p.write_text(p.read_text(encoding="utf-8") + "\n- 新增一行\n", encoding="utf-8")
        s2 = data.signature(self.src)
        self.assertNotEqual(s1, s2)

        # 新来信也改变指纹
        (self.src / "信箱" / "Kai" / "2026-12-15-1500-第二封.md").write_text("---\nfrom: DSH\nto: Kai\ntime: 2026-12-15 15:00\nsubject: 二\n---\n\n正文\n", encoding="utf-8")
        s3 = data.signature(self.src)
        self.assertNotEqual(s2, s3)

    def test_empty_dir_loads_gracefully(self):
        empty = self.root / "空目录"
        empty.mkdir()
        d = data.load(empty)
        self.assertEqual(d.sections, [])
        self.assertEqual(d.topics, [])
        self.assertEqual(d.pending, [])
        self.assertEqual(d.logs, [])


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.area = self.root / "新公共区"

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_and_load(self):
        scaffold.create_area(self.area, now=datetime(2026, 12, 15, 15, 30))
        for rel in ("公告板.md", "登记表.md", "协议.md", "信箱/读我.md", "日志/2026-12.md"):
            self.assertTrue((self.area / rel).is_file(), rel)
        for rel in ("信箱/成员A", "信箱/成员B", "已读"):
            self.assertTrue((self.area / rel).is_dir(), rel)
        self.assertTrue(data.looks_like_public_area(self.area))

        d = data.load(self.area)
        self.assertEqual(d.board_title, "新公共区 · 公告板")
        self.assertIn("新公共区 · 话题登记表", (self.area / "登记表.md").read_text(encoding="utf-8"))
        self.assertEqual([s.title for s in d.sections], ["成员A", "成员B", "共享情报"])
        self.assertEqual(d.sections[0].updated, "2026-12-15 15:30")
        self.assertEqual(d.topics, [])
        self.assertEqual(d.registry_columns, ["话题", "谁在管", "状态", "下一步", "记录在哪"])
        self.assertEqual(d.pending, [])
        self.assertEqual(d.log_count, 1)
        self.assertIn("初始化完成", d.logs[0].entries[0].text)

    def test_name_written_into_titles(self):
        area = self.root / "小王的资料"
        scaffold.create_area(area, now=datetime(2026, 12, 15, 15, 30))
        self.assertTrue((area / "公告板.md").read_text(encoding="utf-8").startswith("# 小王的资料 · 公告板"))
        self.assertTrue((area / "协议.md").read_text(encoding="utf-8").startswith("# 小王的资料 · 协议"))
        scaffold.create_area(self.root / "x", now=datetime(2026, 12, 15, 15, 30), name="自定义名")
        self.assertIn("# 自定义名 · 公告板", (self.root / "x" / "公告板.md").read_text(encoding="utf-8"))

    def test_refuse_non_empty_and_keep_files(self):
        self.area.mkdir()
        keep = self.area / "笔记.md"
        keep.write_text("原有内容", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            scaffold.create_area(self.area)
        self.assertEqual(keep.read_text(encoding="utf-8"), "原有内容")
        self.assertEqual(sorted(p.name for p in self.area.iterdir()), ["笔记.md"])

    def test_ignore_system_junk_when_empty(self):
        self.area.mkdir()
        (self.area / "Thumbs.db").write_bytes(b"x")
        (self.area / "desktop.ini").write_text("x", encoding="utf-8")
        (self.area / ".hidden").write_text("x", encoding="utf-8")
        self.assertTrue(scaffold.is_empty_dir(self.area))
        scaffold.create_area(self.area)
        self.assertTrue((self.area / "公告板.md").is_file())

    def test_custom_members_mail_and_logs(self):
        scaffold.create_area(self.area, members=("小王", "小李"), now=datetime(2026, 12, 15, 15, 30))
        (self.area / "信箱" / "小王" / "2026-12-15-1600-交接.md").write_text(
            "---\nfrom: 小李\nto: 小王\ntime: 2026-12-15 16:00\nsubject: 交接\n---\n\n正文\n",
            encoding="utf-8",
        )
        s1 = data.signature(self.area)
        with open(self.area / "日志" / "2026-12.md", "a", encoding="utf-8") as fh:
            fh.write("- 12-15 16:05 小李：接手任务\n")
        self.assertNotEqual(s1, data.signature(self.area))

        d = data.load(self.area)
        self.assertEqual([l.folder for l in d.pending], ["小王"])
        self.assertEqual((d.pending[0].sender, d.pending[0].receiver), ("小李", "小王"))
        self.assertTrue(d.pending[0].pending)
        self.assertEqual(d.log_count, 2)
        self.assertEqual(d.logs[0].entries[0].who, "小李")
        self.assertEqual(d.logs[0].entries[0].text, "接手任务")
        self.assertEqual([s.title for s in d.sections], ["小王", "小李", "共享情报"])

    def test_bad_members(self):
        with self.assertRaises(ValueError):
            scaffold.create_area(self.area, members=("同名", "同名"))
        with self.assertRaises(ValueError):
            scaffold.create_area(self.area, members=("a/b", "c"))
        self.assertFalse(self.area.exists())

    def test_template_area_gives_example_topics_letter_and_graph(self):
        scaffold.create_area(self.area, members=("阿明", "小美"), now=datetime(2026, 12, 15, 15, 30), template=True)
        d = data.load(self.area)
        self.assertTrue(data.looks_like_public_area(self.area))
        self.assertEqual(len(d.topics), 2)
        self.assertEqual([t.owner for t in d.topics], ["阿明", "小美"])
        self.assertEqual(len(d.pending), 1)
        l = d.pending[0]
        self.assertEqual((l.folder, l.sender, l.receiver), ("小美", "阿明", "小美"))
        self.assertEqual(l.lane, "示例线")
        self.assertEqual(l.rel_folder, "信箱\\小美\\示例线")
        self.assertIn("示例", l.subject)
        self.assertIn("信箱\\阿明\\<对话线>", (self.area / "协议.md").read_text(encoding="utf-8"))
        letter_text = (self.area / "信箱" / "小美" / "示例线" / l.file).read_text(encoding="utf-8")
        self.assertIn("信箱\\阿明\\示例线", letter_text)
        self.assertEqual(len(d.logs[0].entries), 3)
        self.assertEqual({e.who for e in d.logs[0].entries if e.who}, {"阿明", "小美"})
        self.assertIn("初始化完成", " ".join(e.text for e in d.logs[0].entries))
        self.assertTrue((self.area / "协议.md").is_file())
        # 打开就能看到图谱：2 个点、1 条线（示例信 1 条依据）
        ags = agents.ensure_agents_for(agents.normalize_agents(None), ("阿明", "小美"), fresh_defaults=True)
        g = graph.build_graph(d, ags)
        self.assertEqual([n.title for n in g.nodes], ["公共区维护", "示例话题"])
        self.assertEqual(len(g.edges), 1)
        e = g.edges[0]
        self.assertEqual((e.a, e.b, e.weight), (0, 1, 1))
        self.assertEqual(e.items[0]["kind"], "信")
        self.assertTrue(g.nodes[0].key and g.nodes[1].key)
        self.assertNotEqual(g.nodes[0].key, g.nodes[1].key)
        # 空白新建（默认）不会带示例话题和示例信
        blank = self.root / "空白区"
        scaffold.create_area(blank, members=("阿明", "小美"), now=datetime(2026, 12, 15, 15, 30))
        db = data.load(blank)
        self.assertEqual((db.topics, db.pending), ([], []))


class TreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root / "公共区"
        s = self.src
        (s / "日志").mkdir(parents=True)
        (s / "信箱" / "WorkBuddy" / "毕设线").mkdir(parents=True)
        (s / "已读" / "DeepSeek Harness" / "每日委托").mkdir(parents=True)
        (s / "备忘" / "子目录").mkdir(parents=True)
        for rel, text in (
            ("公告板.md", "# 公告板\n"),
            ("登记表.md", "# 登记表\n"),
            ("协议.md", "# 协议\n"),
            ("备忘.md", "# 单个备忘\n"),
            ("备忘/10-十月.md", "# 十月\n"),
            ("备忘/2-二月.md", "# 二月\n"),
            ("备忘/01-一月.md", "# 一月\n"),
            ("备忘/子目录/明细.md", "# 明细\n"),
            ("日志/2026-12.md", "- 12-18 10:00 Kai：记一笔\n"),
            ("信箱/WorkBuddy/毕设线/2026-12-18-1000-来信.md", "---\nsubject: 来信\n---\n正文\n"),
            ("已读/2026-12-17-0900-旧平铺.md", "---\nsubject: 旧\n---\n正文\n"),
            ("已读/DeepSeek Harness/每日委托/2026-12-17-1010-归档.md", "---\nsubject: 归档\n---\n正文\n"),
        ):
            p = s / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        # 非 .md 与隐藏目录不进树
        (s / "信箱" / "Thumbs.db").write_bytes(b"x")
        (s / ".git").mkdir()
        (s / ".git" / "x.md").write_text("x", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_tree_kinds_and_root_order(self):
        nodes = tree.build_tree(self.src)
        rels = [n.rel for n in nodes]
        # 根：约定项固定顺序在前，其余文件夹在前、文件在后
        self.assertEqual(rels, ["公告板.md", "登记表.md", "协议.md", "信箱", "已读", "日志", "备忘", "备忘.md"])
        by = {n.rel: n for n in tree.flatten(nodes)}
        self.assertEqual(by["公告板.md"].kind, "board")
        self.assertEqual(by["登记表.md"].kind, "registry")
        self.assertEqual(by["协议.md"].kind, "doc")
        self.assertEqual(by["备忘.md"].kind, "doc")
        self.assertEqual(by["信箱"].kind, "mail")
        self.assertEqual(by["信箱/WorkBuddy"].kind, "mailbox")
        self.assertEqual(by["信箱/WorkBuddy/毕设线"].kind, "lane")
        self.assertEqual(by["信箱/WorkBuddy/毕设线/2026-12-18-1000-来信.md"].kind, "letter")
        self.assertEqual(by["已读"].kind, "read")
        self.assertEqual(by["已读/DeepSeek Harness"].kind, "readbox")
        self.assertEqual(by["已读/DeepSeek Harness/每日委托"].kind, "readlane")
        self.assertEqual(by["已读/2026-12-17-0900-旧平铺.md"].kind, "letter")
        self.assertEqual(by["日志"].kind, "logs")
        self.assertEqual(by["日志/2026-12.md"].kind, "logmonth")
        self.assertEqual(by["备忘"].kind, "folder")
        self.assertEqual(by["备忘/2-二月.md"].kind, "doc")
        self.assertEqual(by["备忘/子目录"].kind, "folder")
        self.assertEqual(by["备忘/子目录/明细.md"].kind, "doc")
        # 非 md / 隐藏目录不进树
        self.assertNotIn("信箱/Thumbs.db", by)
        self.assertFalse(any(r.startswith(".git") for r in by))
        # label 去掉 .md；文件夹保留原名
        self.assertEqual(by["公告板.md"].label, "公告板")
        self.assertEqual(by["信箱"].label, "信箱")

    def test_nested_order_dirs_first_natural_sort(self):
        nodes = tree.build_tree(self.src)
        memo = tree.find_node(nodes, "备忘")
        self.assertEqual([c.name for c in memo.children], ["子目录", "01-一月.md", "2-二月.md", "10-十月.md"])
        # 自然排序：数字按数值比
        keys = [tree.natural_key(x) for x in ("10-a", "2-b", "01-c", "Z", "a")]
        self.assertEqual(sorted(("10-a", "2-b", "01-c", "Z", "a"), key=tree.natural_key), ["01-c", "2-b", "10-a", "a", "Z"])

    def test_find_ancestors_flatten(self):
        nodes = tree.build_tree(self.src)
        n = tree.find_node(nodes, "信箱/WorkBuddy/毕设线/2026-12-18-1000-来信.md")
        self.assertIsNotNone(n)
        self.assertEqual(tree.ancestors(n.rel), ["信箱", "信箱/WorkBuddy", "信箱/WorkBuddy/毕设线"])
        self.assertEqual(tree.ancestors("日志/2026-12.md"), ["日志"])
        self.assertEqual(tree.ancestors("备忘.md"), [])
        self.assertIsNone(tree.find_node(nodes, "不存在.md"))
        self.assertEqual(tree.build_tree(self.root / "没有"), [])

    def test_expanded_per_dir_persist(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = tmp.name
        try:
            a, b = Path(tmp.name) / "a", Path(tmp.name) / "b"
            cfg = config.load_config()
            self.assertEqual(cfg["tree_expanded"], {})
            self.assertEqual(layout.get_expanded(cfg, a), set())
            layout.set_expanded(cfg, a, {"信箱", "信箱/WorkBuddy", "信箱", ""})
            config.save_config(cfg)
            cfg2 = config.load_config()
            self.assertEqual(layout.get_expanded(cfg2, a), {"信箱", "信箱/WorkBuddy"})
            self.assertEqual(layout.get_expanded(cfg2, b), set())
            self.assertEqual(cfg2["tree_expanded"][layout.dir_key(a)], ["信箱", "信箱/WorkBuddy"])
            # 清空 → 去掉该目录记录
            layout.set_expanded(cfg2, a, set())
            config.save_config(cfg2)
            cfg3 = config.load_config()
            self.assertEqual(layout.get_expanded(cfg3, a), set())
            self.assertNotIn(layout.dir_key(a), cfg3["tree_expanded"])
            # 坏数据清洗
            raw = {"tree_expanded": {"x": ["ok", 3, "", "ok"], "y": "bad"}}
            cfg4 = config.load_config()
            cfg4.update(raw)
            self.assertEqual(config._clean_expanded(cfg4["tree_expanded"]), {"x": ["ok"]})
            self.assertEqual(layout.get_expanded(cfg4, None), set())
        finally:
            if old is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old
            tmp.cleanup()

    def test_find_matches(self):
        from public_area.ui import find_matches

        self.assertEqual(find_matches("abc ABC abc", "abc"), [(0, 3), (4, 7), (8, 11)])
        self.assertEqual(find_matches("你好，你好呀", "你好"), [(0, 2), (3, 5)])
        self.assertEqual(find_matches("aaa", "aa"), [(0, 2)])  # 不重叠
        self.assertEqual(find_matches("abc", ""), [])
        self.assertEqual(find_matches("", "x"), [])
        self.assertEqual(find_matches("abc", "zz"), [])
        self.assertEqual(find_matches("a.b[1]", "."), [(1, 2)])  # 特殊字符按字面义

    def test_signature_watches_custom_doc(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scaffold.create_area(root / "资料")
            area = root / "资料"
            s1 = data.signature(area)
            p = area / "备忘.md"
            p.write_text("# 备忘\n\n第一条\n", encoding="utf-8")
            s3 = data.signature(area)
            self.assertNotEqual(s1, s3)
            ok, txt = data.load_doc(area, "备忘.md")
            self.assertTrue(ok and "第一条" in txt)
            self.assertEqual(data.load_doc(area, "不存在.md"), (False, ""))
            # 子文件夹里新增 .md 也会改变指纹（目录树里能看见）
            (area / "备忘").mkdir()
            (area / "备忘" / "2026-12.md").write_text("# 12 月\n", encoding="utf-8")
            self.assertNotEqual(s3, data.signature(area))
            # 传 docs 参数兼容旧调用
            self.assertEqual(data.signature(area, ["备忘.md"]), data.signature(area))

    def test_agents_per_dir_and_persist(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = tmp.name
        try:
            a, b = Path(tmp.name) / "公共区", Path(tmp.name) / "别人的资料"
            cfg = config.load_config()
            self.assertEqual([x["name"] for x in layout.get_agents_for(cfg, a)], ["DeepSeek Harness", "WorkBuddy"])
            # 给 a 单独设名单：只影响 a，不影响 b 和默认 agents
            mine = [
                {"name": "阿明", "aliases": ["阿明"], "color": "#1d4ed8"},
                {"name": "小美", "aliases": ["小美"], "color": "#047857"},
            ]
            layout.set_agents_for(cfg, a, mine)
            self.assertEqual([x["name"] for x in layout.get_agents_for(cfg, a)], ["阿明", "小美"])
            self.assertEqual([x["name"] for x in layout.get_agents_for(cfg, b)], ["DeepSeek Harness", "WorkBuddy"])
            self.assertEqual([x["name"] for x in cfg["agents"]], ["DeepSeek Harness", "WorkBuddy"])
            config.save_config(cfg)
            cfg2 = config.load_config()
            self.assertEqual([x["name"] for x in layout.get_agents_for(cfg2, a)], ["阿明", "小美"])
            self.assertEqual([x["name"] for x in layout.get_agents_for(cfg2, b)], ["DeepSeek Harness", "WorkBuddy"])
            # 新建另一套资料写自己的名单，不串到已有目录
            layout.set_agents_for(cfg2, b, [{"name": "成员A", "color": "#b45309"}, {"name": "成员B", "color": "#7c3aed"}])
            config.save_config(cfg2)
            cfg3 = config.load_config()
            self.assertEqual([x["name"] for x in layout.get_agents_for(cfg3, a)], ["阿明", "小美"])
            self.assertEqual([x["name"] for x in layout.get_agents_for(cfg3, b)], ["成员A", "成员B"])
            self.assertEqual(len(cfg3["agents_by_dir"]), 2)
        finally:
            if old is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old
            tmp.cleanup()

    def test_graph_pos_per_dir_and_persist(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = tmp.name
        try:
            a, b = Path(tmp.name) / "a", Path(tmp.name) / "b"
            cfg = config.load_config()
            self.assertEqual(layout.get_graph_pos(cfg, a), {})
            layout.set_graph_pos(cfg, a, {"c:毕设": (0.25, 1.2), "a:workbuddy": (-0.1, 0.4)})
            config.save_config(cfg)
            cfg2 = config.load_config()
            self.assertEqual(layout.get_graph_pos(cfg2, a), {"c:毕设": (0.25, 1.2), "a:workbuddy": (-0.1, 0.4)})
            self.assertEqual(layout.get_graph_pos(cfg2, b), {})
            # 坏数据不崩、被丢掉或夹回范围
            layout.set_graph_pos(cfg2, b, {"x": (float("nan"), 0.5), "y": (9, 0.5), "z": (0.2,)})
            got_b = layout.get_graph_pos(cfg2, b)
            self.assertEqual(got_b, {"y": (1.5, 0.5)})
            layout.set_graph_pos(cfg2, a, {})
            layout.set_graph_pos(cfg2, b, {})
            config.save_config(cfg2)
            self.assertEqual(layout.get_graph_pos(config.load_config(), a), {})
            self.assertEqual(config.load_config()["graph_pos"], {})
        finally:
            if old is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old
            tmp.cleanup()


class ThemeConfigTests(unittest.TestCase):
    def test_theme_resolve(self):
        self.assertEqual(theme.resolve("light"), "light")
        self.assertEqual(theme.resolve("dark"), "dark")
        self.assertIn(theme.resolve("auto"), ("light", "dark"))
        self.assertNotEqual(theme.LIGHT["bg"], theme.DARK["bg"])
        # 两套色板 key 必须一致（界面里按 key 取色）
        self.assertEqual(set(theme.LIGHT), set(theme.DARK))

    def test_custom_accent_palette(self):
        default = theme.palette("light")
        self.assertEqual(default["accent"], "#c2410c")
        custom = theme.palette("light", "#1d4ed8")
        self.assertEqual(custom["accent"], "#1d4ed8")
        self.assertNotEqual(custom["accent_soft"], default["accent_soft"])
        self.assertEqual(custom["accent_fg"], "#ffffff")
        self.assertGreaterEqual(theme.contrast(custom["accent"], custom["panel"]), 3.9)
        # 空 / 非法 → 保持默认色板
        self.assertEqual(theme.palette("light", "not-a-color"), default)
        self.assertEqual(theme.palette("light", ""), default)
        # 浅色下太浅的颜色自动压深；深色下太暗的自动提亮
        light_y = theme.palette("light", "#fde047")
        self.assertNotEqual(light_y["accent"], "#fde047")
        self.assertGreaterEqual(theme.contrast(light_y["accent"], light_y["panel"]), 3.9)
        dark_b = theme.palette("dark", "#1d4ed8")
        self.assertNotEqual(dark_b["accent"], "#1d4ed8")
        self.assertGreaterEqual(theme.contrast(dark_b["accent"], dark_b["panel"]), 3.9)
        # 按钮文字色自动选对比度高的那个
        for mode in ("light", "dark"):
            for c in ("#fde047", "#1d4ed8", "#047857", "#ffffff", "#000000", "#c2410c"):
                p = theme.palette(mode, c)
                best = max(theme.contrast("#ffffff", p["accent"]), theme.contrast("#12151a", p["accent"]))
                self.assertAlmostEqual(theme.contrast(p["accent_fg"], p["accent"]), best, places=5)
        self.assertEqual(theme.normalize_accent("#ABC"), "#aabbcc")
        self.assertEqual(theme.normalize_accent("red"), "")

    def test_config_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.environ.get("APPDATA")
            os.environ["APPDATA"] = td
            try:
                cfg = config.load_config()
                for k in ("data_dir", "theme", "accent", "font_zoom", "graph_enabled", "tree_expanded", "agents", "agents_by_dir"):
                    self.assertIn(k, cfg)
                self.assertEqual(cfg["tree_expanded"], {})
                self.assertEqual(cfg["accent"], "")
                self.assertEqual(cfg["font_zoom"], 1.0)
                self.assertIs(cfg["graph_enabled"], False)
                self.assertGreaterEqual(len(cfg["agents"]), 2)
                self.assertIsInstance(cfg["agents_by_dir"], dict)
            finally:
                if old is None:
                    os.environ.pop("APPDATA", None)
                else:
                    os.environ["APPDATA"] = old

    def test_config_accent_and_graph_toggle_persist(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.environ.get("APPDATA")
            os.environ["APPDATA"] = td
            try:
                cfg = config.load_config()
                cfg["accent"] = "#ABCDEF"
                cfg["graph_enabled"] = True
                config.save_config(cfg)
                cfg2 = config.load_config()
                self.assertEqual(cfg2["accent"], "#abcdef")
                self.assertIs(cfg2["graph_enabled"], True)
                # 坏字段清洗
                p = config.config_path()
                import json

                raw = json.loads(p.read_text(encoding="utf-8"))
                raw["accent"] = "orange"
                raw["graph_enabled"] = "yes"
                p.write_text(json.dumps(raw), encoding="utf-8")
                cfg3 = config.load_config()
                self.assertEqual(cfg3["accent"], "")
                self.assertIs(cfg3["graph_enabled"], False)
            finally:
                if old is None:
                    os.environ.pop("APPDATA", None)
                else:
                    os.environ["APPDATA"] = old


class AgentTests(unittest.TestCase):
    def test_defaults(self):
        ags = agents.normalize_agents(None)
        # 正式大名：DeepSeek Harness / WorkBuddy；DSH、阿深、Kai 只是匹配词（自称/简称）
        self.assertEqual([a["name"] for a in ags], ["DeepSeek Harness", "WorkBuddy"])
        self.assertEqual(ags[0]["color"], "#1d4ed8")   # DeepSeek Harness 蓝
        self.assertEqual(ags[1]["color"], "#047857")   # WorkBuddy 绿
        self.assertIn("DSH", ags[0]["aliases"])
        self.assertIn("阿深", ags[0]["aliases"])
        self.assertIn("Kai", ags[1]["aliases"])
        self.assertEqual(agents.normalize_agents("坏数据")[0]["name"], "DeepSeek Harness")
        self.assertEqual(agents.normalize_agents([])[0]["name"], "DeepSeek Harness")

    def test_legacy_name_migrates(self):
        ags = agents.normalize_agents([{"name": "DSH", "aliases": ["阿深"], "color": "#1d4ed8"}])
        self.assertEqual(ags[0]["name"], "DeepSeek Harness")
        self.assertEqual(ags[0]["color"], "#1d4ed8")
        self.assertIn("DSH", ags[0]["aliases"])
        self.assertIn("阿深", ags[0]["aliases"])

    def test_normalize_and_color(self):
        self.assertEqual(agents.normalize_color("#ABC"), "#aabbcc")
        self.assertEqual(agents.normalize_color("red", "#123456"), "#123456")
        ags = agents.normalize_agents([
            {"name": " A ", "aliases": "x, y", "color": "#fff"},
            {"name": "A", "aliases": ["dup"]},          # 重名丢掉
            {"name": "B", "aliases": [], "color": "bad"},  # 空 alias → 用名字；坏色 → 兜底
            "bad",
        ])
        self.assertEqual([a["name"] for a in ags], ["A", "B"])
        self.assertEqual(ags[0]["aliases"], ["x", "y"])
        self.assertEqual(ags[1]["aliases"], ["B"])

    def test_owner_matching_uses_leading_token(self):
        ags = agents.normalize_agents(None)
        self.assertEqual(agents.agent_index_for("Kai · 毕设对话", ags), 1)
        self.assertEqual(agents.agent_index_for("Kai · **界面新对话**（阿深只排任务+验收）", ags), 1)  # 括号里提阿深不算
        self.assertEqual(agents.agent_index_for("阿深（DSH）", ags), 0)
        self.assertEqual(agents.agent_index_for("DSH", ags), 0)
        self.assertEqual(agents.agent_index_for("DeepSeek Harness", ags), 0)
        self.assertEqual(agents.agent_index_for("DeepSeek Harness · 每日委托", ags), 0)
        self.assertEqual(agents.agent_index_for("WorkBuddy · 毕设对话", ags), 1)
        self.assertEqual(agents.agent_index_for("WorkBuddy", ags), 1)
        self.assertEqual(agents.agent_index_for("Kai（界面对话）", ags), 1)
        self.assertEqual(agents.agent_index_for("路人甲", ags), -1)
        self.assertEqual(agents.agent_index_for("", ags), -1)

    def test_blend_and_dark_text(self):
        self.assertEqual(agents.blend("#ff0000", "#ffffff", 1.0), "#ff0000")
        self.assertEqual(agents.blend("#ff0000", "#ffffff", 0.0), "#ffffff")
        mid = agents.blend("#1d4ed8", "#fffdf9", 0.11)
        self.assertTrue(mid.startswith("#") and len(mid) == 7)
        dark = theme.DARK
        soft = agents.soft_bg("#1d4ed8", dark, True)
        self.assertNotEqual(soft, dark["panel"])
        self.assertNotEqual(agents.node_bg("#1d4ed8", dark, True), soft)  # 图谱节点底比徽标底更实
        self.assertNotEqual(agents.text_on("#1d4ed8", True), "#1d4ed8")
        self.assertEqual(agents.text_on("#1d4ed8", False), "#1d4ed8")

    def test_next_color_and_name(self):
        ags = agents.normalize_agents(None)
        self.assertNotIn(agents.next_color(ags), {a["color"] for a in ags})
        self.assertEqual(agents.next_agent_name(ags), "Agent1")
        ags.append({"name": "Agent1", "aliases": ["Agent1"], "color": "#000000"})
        self.assertEqual(agents.next_agent_name(ags), "Agent2")

    def test_ensure_agents_for_new_members(self):
        defaults = agents.normalize_agents(None)
        self.assertTrue(agents.is_default_agents(defaults))
        # 已有名单：缺的成员名补进来并自动配色，已有的不重复加
        out = agents.ensure_agents_for(defaults, ("成员A", "成员B"))
        self.assertEqual([a["name"] for a in out], ["DeepSeek Harness", "WorkBuddy", "成员A", "成员B"])
        self.assertEqual(len({a["color"] for a in out}), 4)
        self.assertEqual([a["name"] for a in agents.ensure_agents_for(out, ("成员A",))], [a["name"] for a in out])
        # 第一次用（出厂默认）：换成成员名，不留用不上的默认两项；成员名给上色
        fresh = agents.ensure_agents_for(defaults, ("小王", "小李"), fresh_defaults=True)
        self.assertEqual([a["name"] for a in fresh], ["小王", "小李"])
        self.assertTrue(all(a["color"].startswith("#") for a in fresh))
        # 已不是默认名单时 fresh_defaults 也不清空别人的配置
        keep = agents.ensure_agents_for(defaults, ("成员A", "成员B"), fresh_defaults=False)
        self.assertEqual(len(keep), 4)
        self.assertFalse(agents.is_default_agents(out))
        # 用正式大名/别名能对上的不重复添加
        same = agents.ensure_agents_for(defaults, ("DeepSeek Harness", "Kai"))
        self.assertEqual(len(same), 2)


class GraphTests(unittest.TestCase):
    def _data(self, tmp: Path):
        area = tmp / "资料"
        (area / "日志").mkdir(parents=True)
        (area / "信箱" / "DSH").mkdir(parents=True)
        (area / "信箱" / "Kai").mkdir(parents=True)
        (area / "已读").mkdir()
        (area / "公告板.md").write_text(
            "# 资料 · 公告板\n\n## DeepSeek Harness\n- 在做：维护\n\n## WorkBuddy\n- 在做：写代码\n",
            encoding="utf-8",
        )
        (area / "登记表.md").write_text(
            "# 资料 · 话题登记表\n\n| 话题 | 谁在管 | 状态 | 下一步 | 记录在哪 |\n|---|---|---|---|---|\n"
            "| 毕设（文档 + 代码 + 硬件） | WorkBuddy · 毕设对话 | 串口通过 | 写综述 | `D:////x////毕业设计.md` |\n"
            "| 每日委托（排今天的） | DeepSeek Harness | 今天排界面 | 明天再排 | `Obsidian\\每日委托\\` |\n"
            "| 求职投递（实习对话） | WorkBuddy · 实习对话 | 投了 2 家 | 继续投 | `Obsidian\\主线.md` |\n"
            "| 公共区界面 + GitHub（新开） | WorkBuddy · 界面对话 | 点=毕设/求职投递/每日委托/公共区界面/Linux 学习线 | 做图谱 | `D:////x////public-area////` |\n"
            "| 公共区维护（协议/表格本身） | DeepSeek Harness | 正常运行 | — | 本目录 `协议.md` |\n"
            "| Linux 学习线（12-15 新开） | WorkBuddy · Linux 对话 | WSL 装好 | chmod | `D:////x////毕业设计.md` |\n",
            encoding="utf-8",
        )
        # 1) 发信人带线名「毕设线」，主题没提别的线 → 连到收信 agent 的主线（每日委托）
        (area / "信箱" / "DSH" / "2026-12-15-1500-串口.md").write_text(
            "---\nfrom: WorkBuddy（毕设线）\nto: DeepSeek Harness\ntime: 2026-12-15 15:00\nsubject: 串口通过\n---\n\n串口点 5b 过了。\n",
            encoding="utf-8",
        )
        # 2) DSH → Kai 主题点名「公共区界面」→ 界面线 ↔ 每日委托
        (area / "已读" / "2026-12-15-1600-界面.md").write_text(
            "---\nfrom: DSH\nto: Kai\ntime: 2026-12-15 16:00\nsubject: 新任务：公共区界面\n---\n\n界面继续做。\n",
            encoding="utf-8",
        )
        # 3) 一封信主题里同时点名毕设和实习 → 两条线直接相连
        (area / "已读" / "2026-12-08-1554-分工.md").write_text(
            "---\nfrom: Kai\nto: DSH\ntime: 2026-12-08 15:54\nsubject: 澄清分工：毕设与实习分开记\n---\n\n毕设与实习分开记。\n",
            encoding="utf-8",
        )
        # 4) 界面线的长状态信：正文里反复出现毕设/求职/每日委托，也只按主题算，不拉出杂线
        (area / "已读" / "2026-12-15-1620-界面进展.md").write_text(
            "---\nfrom: Kai（界面对话）\nto: DSH\ntime: 2026-12-15 16:20\nsubject: 界面 v0.6 进展\n---\n\n"
            "登记表里的线：毕设、求职投递、每日委托、公共区界面；毕设的进度另记；求职投递另记；每日委托另记；毕设与求职投递都要同步。\n",
            encoding="utf-8",
        )
        return data.load(area)

    def test_build_graph_nodes_edges_and_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._data(Path(td))
            g = graph.build_graph(d, agents.normalize_agents(None))
            # 公共区维护与每日委托都只写 agent（同一主线）→ 合并，不单独成点
            self.assertEqual(
                [n.title for n in g.nodes],
                ["毕设", "每日委托", "求职投递", "公共区界面 + GitHub", "Linux 学习线"],
            )
            self.assertEqual([n.agent for n in g.nodes], [1, 0, 1, 1, 1])
            self.assertEqual(len(g.nodes), 5)
            # 毕设 ↔ 每日委托（发信人线名 + 兜底）
            e01 = g.edge(0, 1)
            self.assertIsNotNone(e01)
            self.assertTrue(any(it["kind"] == "信" and "串口" in it["title"] for it in e01.items))
            # 界面 ↔ 每日委托：两封信（DSH 派任务 + 界面进展兜底），不因长状态/长正文连到别人
            e13 = g.edge(1, 3)
            self.assertIsNotNone(e13)
            self.assertEqual(e13.weight, 2)
            self.assertTrue(all(it["kind"] == "信" for it in e13.items))
            self.assertIsNone(g.edge(0, 3))   # 界面↔毕设：正文里提了毕设也不算
            self.assertIsNone(g.edge(2, 3))   # 界面↔求职：正文/状态里提了也不算
            # 毕设 ↔ 求职（主题同时点名）
            e02 = g.edge(0, 2)
            self.assertIsNotNone(e02)
            self.assertTrue(any("分工" in it["title"] for it in e02.items))
            # 同记一处：毕设与 Linux 学习线的记录路径指向同一文件
            e04 = g.edge(0, 4)
            self.assertIsNotNone(e04)
            self.assertTrue(any(it["kind"] == "同记" for it in e04.items))
            # 每条边都有依据；a < b；都有 weight
            for e in g.edges:
                self.assertLess(e.a, e.b)
                self.assertGreater(e.weight, 0)
                for it in e.items:
                    for key in ("kind", "title", "meta", "body"):
                        self.assertIn(key, it)
            # 邻居 / 度数
            self.assertIn(1, [nid for nid, _ in g.neighbors(0)])
            self.assertEqual(g.degree(1), 2)
            # 没有写入数据目录里的额外文件
            self.assertFalse(any(p.name in ("graph.json", "关系.md") for p in d.src.iterdir()))

    def test_layout_positions_deterministic_and_in_range(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._data(Path(td))
            g = graph.build_graph(d, agents.normalize_agents(None))
            p1 = graph.layout_positions(g)
            p2 = graph.layout_positions(g)
            self.assertEqual(p1, p2)
            self.assertEqual(set(p1), {n.id for n in g.nodes})
            for x, y in p1.values():
                self.assertTrue(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0)
            self.assertEqual(len(set(p1.values())), len(g.nodes))
            # 拉满画布：至少有一个点在 0.14 附近、一个在 0.86 附近
            xs = [x for x, _ in p1.values()]
            self.assertLessEqual(min(xs), 0.16)
            self.assertGreaterEqual(max(xs), 0.84)
            empty = graph.Graph()
            self.assertEqual(graph.layout_positions(empty), {})

    def test_short_title_and_blocks_text(self):
        self.assertEqual(graph.short_title("毕设（文档 + 代码）"), "毕设")
        self.assertEqual(graph.short_title("公共区界面 + GitHub（12-15 新开）"), "公共区界面 + GitHub")
        txt = graph.blocks_text([{"type": "p", "text": "段落"}, {"type": "ul", "items": ["甲", "乙"]}])
        self.assertIn("段落", txt)
        self.assertIn("• 甲", txt)



class SearchTests(unittest.TestCase):
    def _mk(self, td: str) -> Path:
        root = Path(td)
        (root / "公告板.md").write_text("# 公告板\n\n今天处理 SD 卡槽的坑。\n", encoding="utf-8")
        (root / "备忘").mkdir()
        (root / "备忘" / "2026-12.md").write_text("# 备忘\n\nsd 模块到货了\n- 第二处 sd\n", encoding="utf-8")
        (root / "备忘" / "sd卡槽.md").write_text("# 另一个名字里带它的\n\n无关正文\n", encoding="utf-8")
        (root / ".hidden").mkdir()
        (root / ".hidden" / "x.md").write_text("SD 不该搜到\n", encoding="utf-8")
        (root / "备忘" / ".点开头.md").write_text("SD 也不该搜到\n", encoding="utf-8")
        (root / "笔记.txt").write_text("SD 非 md 不搜\n", encoding="utf-8")
        return root

    def test_name_and_content_hits_sorted(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._mk(td)
            res = search.search_all(r, "SD")
            self.assertEqual(res["file_count"], 3)
            self.assertEqual(res["name_count"], 1)
            self.assertEqual(res["truncated"], 0)
            rels = [f["rel"] for f in res["files"]]
            # 文件名命中的排最前；其余按相对路径自然排序（根下文件在前、子目录在后）
            self.assertEqual(rels, ["备忘/sd卡槽.md", "公告板.md", "备忘/2026-12.md"])
            self.assertEqual(res["hit_count"], 3)
            by = {f["rel"]: f for f in res["files"]}
            self.assertTrue(by["备忘/sd卡槽.md"]["name"])
            self.assertEqual(by["备忘/sd卡槽.md"]["total"], 0)
            self.assertEqual(by["备忘/sd卡槽.md"]["hits"], [])
            h = by["公告板.md"]["hits"][0]
            self.assertEqual(h["line"], 3)
            self.assertEqual(h["match"], "SD")
            self.assertIn("卡槽", h["after"])
            self.assertIn("今天处理", h["before"])
            self.assertEqual(by["备忘/2026-12.md"]["total"], 2)
            self.assertEqual([x["line"] for x in by["备忘/2026-12.md"]["hits"]], [3, 4])

    def test_limits_and_truncation(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._mk(td)
            res = search.search_all(r, "sd", max_files=1, max_per_file=1)
            self.assertEqual(res["file_count"], 3)
            self.assertEqual(len(res["files"]), 1)
            self.assertEqual(res["truncated"], 2)
            self.assertEqual(res["hit_count"], 3)
            self.assertEqual(res["files"][0]["rel"], "备忘/sd卡槽.md")
            self.assertEqual(res["files"][0]["hits"], [])
            res2 = search.search_all(r, "sd", max_files=10, max_per_file=1)
            f = next(x for x in res2["files"] if x["rel"] == "备忘/2026-12.md")
            self.assertEqual(f["total"], 2)
            self.assertEqual(len(f["hits"]), 1)
            g = next(x for x in res2["files"] if x["rel"] == "公告板.md")
            self.assertEqual(g["total"], 1)
            self.assertEqual(len(g["hits"]), 1)

    def test_same_line_multiplicity_total_vs_one_snippet(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.md").write_text("前文 sd 和 SD 同一行\n", encoding="utf-8")
            res = search.search_all(root, "sd")
            self.assertEqual(res["hit_count"], 2)
            f = res["files"][0]
            self.assertEqual(f["total"], 2)
            self.assertEqual(len(f["hits"]), 1)
            self.assertEqual(f["hits"][0]["more"], 1)
            self.assertEqual(f["hits"][0]["match"], "sd")

    def test_empty_and_missing(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._mk(td)
            for q in ("", "   ", "不存在词xyz"):
                res = search.search_all(r, q)
                self.assertEqual(res["file_count"], 0)
                self.assertEqual(res["files"], [])
                self.assertEqual(res["hit_count"], 0)
            res = search.search_all(Path(td) / "nope", "SD")
            self.assertEqual(res["file_count"], 0)


class ZoomConfigTests(unittest.TestCase):
    def test_normalize_zoom_clamps_and_rejects_garbage(self):
        self.assertEqual(config.normalize_zoom(1), 1.0)
        self.assertEqual(config.normalize_zoom("1.2"), 1.2)
        self.assertEqual(config.normalize_zoom(0.1), 0.8)
        self.assertEqual(config.normalize_zoom(9), 1.5)
        self.assertEqual(config.normalize_zoom("abc"), 1.0)
        self.assertEqual(config.normalize_zoom(None), 1.0)
        self.assertEqual(config.normalize_zoom(True), 1.0)
        self.assertEqual(config.normalize_zoom(float("nan")), 1.0)

    def test_font_zoom_persist_and_bad_value(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.environ.get("APPDATA")
            os.environ["APPDATA"] = td
            try:
                cfg = config.load_config()
                cfg["font_zoom"] = 1.3000000000000003
                config.save_config(cfg)
                self.assertEqual(config.load_config()["font_zoom"], 1.3)
                p = config.config_path()
                import json

                raw = json.loads(p.read_text(encoding="utf-8"))
                raw["font_zoom"] = "huge"
                p.write_text(json.dumps(raw), encoding="utf-8")
                self.assertEqual(config.load_config()["font_zoom"], 1.0)
                raw["font_zoom"] = 5
                p.write_text(json.dumps(raw), encoding="utf-8")
                self.assertEqual(config.load_config()["font_zoom"], 1.5)
            finally:
                if old is None:
                    os.environ.pop("APPDATA", None)
                else:
                    os.environ["APPDATA"] = old


if __name__ == "__main__":
    unittest.main()
