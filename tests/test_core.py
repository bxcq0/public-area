# -*- coding: utf-8 -*-
"""无界面自测：Markdown 解析、数据解析、指纹变化、配置读写（用临时目录，不碰真实数据）。"""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from public_area import config, data, markdown, scaffold, theme  # noqa: E402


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
        self.assertEqual([s.title for s in d.sections], ["成员A", "成员B", "共享情报"])
        self.assertEqual(d.sections[0].updated, "2026-12-15 15:30")
        self.assertEqual(d.topics, [])
        self.assertEqual(d.registry_columns, ["话题", "谁在管", "状态", "下一步", "记录在哪"])
        self.assertEqual(d.pending, [])
        self.assertEqual(d.log_count, 1)
        self.assertIn("公共区已创建", d.logs[0].entries[0].text)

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


class ThemeConfigTests(unittest.TestCase):
    def test_theme_resolve(self):
        self.assertEqual(theme.resolve("light"), "light")
        self.assertEqual(theme.resolve("dark"), "dark")
        self.assertIn(theme.resolve("auto"), ("light", "dark"))
        self.assertNotEqual(theme.LIGHT["bg"], theme.DARK["bg"])
        # 两套色板 key 必须一致（界面里按 key 取色）
        self.assertEqual(set(theme.LIGHT), set(theme.DARK))

    def test_config_defaults(self):
        cfg = config.load_config()
        for k in ("data_dir", "theme"):
            self.assertIn(k, cfg)


if __name__ == "__main__":
    unittest.main()
