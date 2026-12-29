"""今回の収集で新規求人があったかを調べ、0件が続いていたら警告する。

jleague_jobs.md の見出しを直前のコミットと比べて新規件数を数え、
0件が続いた回数を collect_zero_streak.txt に残す。
::warning:: の行は GitHub Actions の実行画面の上部に表示される。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

SOURCE = "jleague_jobs.md"
STATE = Path("collect_zero_streak.txt")
WARN_AT = 2  # 週2回の実行なので、2回連続＝約1週間新着なし


def titles(text: str) -> set[str]:
    return set(re.findall(r"^##\s*(.+?)\s*$", text, re.MULTILINE))


def skipped_sources(report: str) -> list[str]:
    """収集レポートの表で「未実施」になっている情報源の名前。"""
    return [m.strip() for m in re.findall(r"^\|([^|\n]+)\|\s*未実施", report, re.MULTILINE)]


def liveness_skipped(report: str) -> bool:
    """生存確認の欄が「未実施」になっているか。"""
    section = re.search(r"^## 生存確認.*?(?=^## |\Z)", report, re.MULTILINE | re.DOTALL)
    return section is None or "未実施" in section.group(0)


def next_streak(before: str, after: str, streak: int) -> tuple[int, int]:
    new = len(titles(after) - titles(before))
    return new, 0 if new else streak + 1


def problems(streak: int, report: str) -> list[str]:
    """人が確認すべき状態の一覧。空なら問題なし。"""
    found = []
    if streak >= WARN_AT:
        found.append(f"求人収集が{streak}回連続で新規0件です")
    if not report:
        found.append("収集レポートがありません")
        return found
    skipped = skipped_sources(report)
    if skipped:
        found.append(f"未実施の情報源が{len(skipped)}件あります：{'、'.join(skipped)}")
    if liveness_skipped(report):
        found.append("掲載中かの確認（生存確認）が実施されていません")
    return found


def gate() -> int:
    """保存が終わった後に呼ぶ。問題があれば 1 を返し、ワークフローを失敗させて通知を出す。"""
    try:
        streak = int(STATE.read_text().strip())
    except (OSError, ValueError):
        streak = 0
    try:
        report = Path("collect_report.md").read_text(encoding="utf-8")
    except OSError:
        report = ""
    found = problems(streak, report)
    for p in found:
        print(f"::error::{p}")
    return 1 if found else 0


def main() -> None:
    before = subprocess.run(["git", "show", f"HEAD:{SOURCE}"], capture_output=True,
                            text=True, encoding="utf-8", check=True).stdout
    after = Path(SOURCE).read_text(encoding="utf-8")
    try:
        streak = int(STATE.read_text().strip())
    except (OSError, ValueError):
        streak = 0
    new, streak = next_streak(before, after, streak)
    STATE.write_text(f"{streak}\n")

    message = f"新規求人：{new}件／0件連続：{streak}回"
    print(message)
    if streak >= WARN_AT:
        message = f"求人収集が{streak}回連続で新規0件です。収集元を確認してください"
        print(f"::warning::{message}")
    try:
        report = Path("collect_report.md").read_text(encoding="utf-8")
    except OSError:
        report = ""
    skipped = skipped_sources(report)
    if liveness_skipped(report):
        print("::warning::掲載中かの確認（生存確認）が実施されていません")
    if skipped:
        print(f"::warning::未実施の情報源が{len(skipped)}件あります：{'、'.join(skipped)}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(message + "\n")


if __name__ == "__main__":
    if "--gate" in sys.argv:
        sys.exit(gate())
    main()
