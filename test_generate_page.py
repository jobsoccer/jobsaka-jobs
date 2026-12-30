"""generate_page.py の読み取りと締切判定のテスト。実行：python3 -m unittest"""
import re
import unittest
from datetime import date, datetime

import generate_page as g


def block(points="", fields="", posted="2026/12/29"):
    return (f"---\n## テストFC｜営業\n- 📅 取得日時：{posted}\n- 💼 雇用形態：正社員\n- 📍 勤務地：東京都\n{fields}"
            f"\n### X\n```\n【Jリーグ求人】⚽テストFC\n{points}\n```\n\n### URL\n```\nhttps://example.com/1\n```\n")


def entry(**kw):
    return g.parse_entries(block(**kw))[0]


class Extract(unittest.TestCase):
    def test_salary_from_post(self):
        self.assertEqual(entry(points="✅ 月給265,000円〜・賞与年2回")["salary"], "月給265,000円〜")
        self.assertEqual(entry(points="✅ 想定年収900万〜1199万円")["salary"], "想定年収900万〜1199万円")

    def test_salary_without_amount_is_blank(self):
        self.assertEqual(entry(points="✅ 月給制・賞与年1回・フレックス")["salary"], "")

    def test_deadline_from_post(self):
        self.assertEqual(entry(points="✅ 経験不問・応募は1/20まで")["deadline"], "1/20まで")
        self.assertEqual(entry(points="✅ 採用者が決まり次第終了")["deadline"], "採用者が決まり次第終了")

    def test_fields_win_over_post(self):
        e = entry(points="✅ 月給20万円・応募は1/20まで", fields="- 💰 給与：月給30万円\n- ⏰ 応募締切：2027/02/10\n")
        self.assertEqual((e["salary"], e["deadline"]), ("月給30万円", "2027/02/10"))

    def test_url_is_kept(self):
        self.assertEqual(entry()["url"], "https://example.com/1")


class Deadline(unittest.TestCase):
    posted = datetime(2026, 12, 29)

    def test_dates(self):
        for text, want in {"1/20まで": date(2027, 1, 20), "2027年1月末まで": date(2027, 1, 31),
                           "12月末まで": date(2026, 12, 31), "2027/02/10": date(2027, 2, 10),
                           "採用者が決まり次第終了": None, "": None}.items():
            self.assertEqual(g.deadline_date(text, self.posted), want, text)

    def test_label_adds_missing_year(self):
        self.assertEqual(g.deadline_label(entry(points="✅ 応募は1/20まで")), "2027年1月20日まで")
        self.assertEqual(g.deadline_label(entry(points="✅ 応募は2027年1月末まで")), "2027年1月末まで")
        self.assertEqual(g.deadline_label(entry()), g.UNKNOWN)

    def test_expired_only_after_the_day(self):
        e = entry(points="✅ 応募は1/20まで")
        self.assertFalse(g.is_expired(e, datetime(2027, 1, 20, 23, 0)))
        self.assertTrue(g.is_expired(e, datetime(2027, 1, 21, 0, 1)))


class Page(unittest.TestCase):
    def test_anchor_appears_once_per_job(self):
        """jobsaka-x-poster は id="job-…" で掲載中かを判定する。"""
        e = entry()
        page = g.render_html([e], "2026年12月30日 11:00")
        self.assertEqual(re.findall(r'id="(job-[0-9a-f]{8})"', page), [e["slug"]])

    def test_next_links_are_tracked_in_every_card(self):
        """応募ボタン下の案内は、既存のCTAと区別して数えられること。"""
        page = g.render_html([entry(), entry()], "2026年12月30日 11:00")
        for url, event, position in ((g.INTERVIEW_NOTE_URL, "note_cta_click", "card-interview"),
                                     (g.LINE_ADD_URL, "line_cta_click", "card-line")):
            self.assertEqual(page.count(
                f'href="{url}" target="_blank" rel="noopener noreferrer" data-track="{event}"'
                f' data-track-cta-position="{position}" data-track-job-name="テストFC｜営業"'), 2)

    def test_empty_page(self):
        page = g.render_html([], "2026年12月30日 11:00")
        self.assertIn("現在掲載中の求人はありません", page)
        self.assertNotIn("<table", page)


if __name__ == "__main__":
    unittest.main()
