"""jleague_jobs.md を読み込み、求人一覧ページ（docs/index.html）と
サイトマップ（docs/sitemap.xml）を生成する。"""
from __future__ import annotations

import hashlib
import html
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SOURCE = Path("jleague_jobs.md")
OUTPUT = Path("docs/index.html")
SITEMAP = Path("docs/sitemap.xml")
PAGE_URL = "https://jobsoccer.github.io/jobsaka-jobs/"
MAX_ENTRIES = 40
# 掲載終了の明示検知（jleague-jobsスキルの生存確認）をすり抜けた「放置」求人の保険。
# 取得日時からこの日数を超えたら、URLの生死に関わらず一覧から落とす。
MAX_AGE_DAYS = 45
# 給与・締切を読み取れなかったときの表示。推測で埋めない
UNKNOWN = "募集要項で確認"
JST = timezone(timedelta(hours=9))

# GA4測定ID（G-XXXXXXXXXX）。空のままなら計測タグを一切出力しない。
# docs/line/index.html にも同じIDを入れること
GA_MEASUREMENT_ID = "G-355S4P1X4K"
NOTE_SET_URL = "https://note.com/jobsoccer/m/m380a8dc93253"
LINE_ADD_URL = "https://jobsoccer.github.io/jobsaka-jobs/line/"
SHINDAN_URL = "https://jobsoccer.github.io/jobsaka-jobs/shindan/"
# 求人カードの「応募前に読む」リンク先（看板記事・書類選考突破マニュアル ¥1,000）。
# LINE配信ではnoteへのリンクが0クリックで、押されるのは求人一覧だけだった（2026-08-11・09-16）。
# 応募を決めた瞬間の人に、有料記事はカードの中で1本だけ見せる。
PREPARE_NOTE_URL = "https://note.com/jobsoccer/n/nb725ec203e18"
# 応募ボタンの下に常に出す案内の行き先（無料の面接記事）。
# 応募先へ進んだあと一覧に戻る人が少ないため、戻る理由として置く。
# 効果は cta_position の card-interview / card-line で見る。60日で変化がなければ外す。
INTERVIEW_NOTE_URL = "https://note.com/jobsoccer/n/nd2089f362693"
# 求人カードを何件表示したあとに、リスト内CTAを差し込むか（複数指定可）。
# 深くスクロールする人にも届くよう、序盤と中盤の2箇所に置く。
INLINE_CTA_POSITIONS = {3: "inline-1", 15: "inline-2"}


def render_analytics_head() -> str:
    """GA4の基本タグ。測定IDが未設定なら何も出力しない。"""
    if not GA_MEASUREMENT_ID:
        return ""
    gid = GA_MEASUREMENT_ID
    return (
        f'<script async src="https://www.googletagmanager.com/gtag/js?id={gid}"></script>\n'
        "<script>\n"
        "window.dataLayer = window.dataLayer || [];\n"
        "function gtag(){dataLayer.push(arguments);}\n"
        "gtag('js', new Date());\n"
        f"gtag('config', '{gid}');\n"
        "</script>"
    )


def render_tracking_script() -> str:
    """data-track が付いた要素のクリックをGA4イベントとして送る。

    data-track         … イベント名
    data-track-<名前>  … イベントパラメータ（ハイフンはアンダースコアに変換）
    """
    if not GA_MEASUREMENT_ID:
        return ""
    return TRACKING_JS


TRACKING_JS = """<script>
(function () {
  document.addEventListener('click', function (ev) {
    var t = ev.target;
    if (!t || typeof t.closest !== 'function') return;
    var el = t.closest('[data-track]');
    if (!el || typeof window.gtag !== 'function') return;
    var params = {};
    for (var i = 0; i < el.attributes.length; i++) {
      var a = el.attributes[i];
      if (a.name.indexOf('data-track-') === 0) {
        params[a.name.slice(11).replace(/-/g, '_')] = a.value;
      }
    }
    window.gtag('event', el.getAttribute('data-track'), params);
  }, true);

  // フッターCTA（求人を見終わったあとの本命セクション）に到達したかを1回だけ計測する。
  var ctaSection = document.getElementById('footer-cta-section');
  if (ctaSection && typeof window.IntersectionObserver === 'function') {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting && typeof window.gtag === 'function') {
          window.gtag('event', 'footer_cta_view');
          observer.disconnect();
        }
      });
    }, { threshold: 0.5 });
    observer.observe(ctaSection);
  }
})();
</script>"""


def job_slug(club: str, role: str) -> str:
    """求人カードのアンカーID。X投稿から該当求人に直接着地させるために使う。

    jobsaka-x-poster の refill_posts.py が同じ規則でURLを組み立てるため、
    変更する場合は両方を必ず揃えること。
    """
    key = "｜".join(part for part in (club.strip(), role.strip()) if part)
    return "job-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]


def split_points(draft: str) -> list[str]:
    """X投稿文の「✅」の行を「・」「｜」で区切った語句にする。"""
    points = []
    for line in draft.splitlines():
        line = line.strip()
        if line.startswith("✅"):
            points += [p.strip() for p in re.split(r"[・｜|]", line.lstrip("✅ ")) if p.strip()]
    return points


def find_salary(block: str, draft: str) -> str:
    """「💰 給与」の行があればそれを、なければX投稿文から金額を含む語句を拾う。"""
    field = re.search(r"💰\s*給与[：:][ \t]*(\S.*)", block)
    if field:
        return field.group(1).strip()
    for point in split_points(draft):
        if re.search(r"\d", point) and re.search(r"月給|月収|年収|年俸|時給", point):
            return point
    return ""


def find_deadline(block: str, draft: str) -> str:
    """「⏰ 応募締切」の行があればそれを、なければX投稿文から締切の語句を拾う。"""
    field = re.search(r"⏰\s*応募締切[：:][ \t]*(\S.*)", block)
    if field:
        return field.group(1).strip()
    for point in split_points(draft):
        if re.search(r"次第終了|締切|〆切", point) or re.search(r"\d.*まで", point):
            return re.sub(r"^応募(は|締切[はが：:]?)\s*", "", point)
    return ""


def deadline_date(deadline: str, posted: datetime | None) -> date | None:
    """締切の文言を日付にする。年がなければ取得日時より後になる年とみなす。"""
    m = re.search(r"(?:(\d{4})[年/])?(\d{1,2})(?:月|/)(?:(\d{1,2})|末)", deadline)
    if not m:
        return None
    month = int(m.group(2))
    if m.group(1):
        year = int(m.group(1))
    elif posted:
        year = posted.year + (1 if month < posted.month else 0)
    else:
        return None
    try:
        if m.group(3):
            return date(year, month, int(m.group(3)))
        return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    except ValueError:
        return None


def deadline_label(entry: dict) -> str:
    """締切の表示。「1/20まで」のように年がない日付には年を補う。"""
    deadline = entry["deadline"]
    day = deadline_date(deadline, parse_date(entry))
    if day and not re.search(r"\d{4}", deadline):
        return f"{day.year}年{day.month}月{day.day}日まで"
    return deadline or UNKNOWN


def parse_entries(text: str) -> list[dict]:
    blocks = re.split(r"\n-{3,}\n", text)
    entries = []
    for block in blocks:
        block = block.strip()
        block = re.sub(r"^-{3,}\s*\n", "", block).strip()
        if not block.startswith("##"):
            continue

        title_match = re.search(r"^##\s*(.+?)\s*[|｜]\s*(.+)$", block, re.MULTILINE)
        if not title_match:
            continue

        date_match = re.search(r"📅\s*取得日時[：:]\s*(.+)", block)
        company_match = re.search(r"🏢\s*掲載企業[：:]\s*(.+)", block)
        employment_match = re.search(r"💼\s*雇用形態[：:]\s*(.+)", block)
        location_match = re.search(r"📍\s*勤務地[：:]\s*(.+)", block)

        checked_match = re.search(r"生存確認日[：:]\s*([\d/]+)", block)

        url = ""
        code_blocks = re.findall(r"```[^\n]*\n(.*?)```", block, re.DOTALL)
        draft = code_blocks[0] if code_blocks else ""
        for code_block in code_blocks:
            candidate = code_block.strip().splitlines()[0].strip() if code_block.strip() else ""
            if candidate.startswith("http"):
                url = candidate

        entries.append({
            "club": title_match.group(1).strip(),
            "role": title_match.group(2).strip(),
            "slug": job_slug(title_match.group(1), title_match.group(2)),
            "date": date_match.group(1).strip() if date_match else "",
            "company": company_match.group(1).strip() if company_match else "",
            "employment": employment_match.group(1).strip() if employment_match else "",
            "location": location_match.group(1).strip() if location_match else "",
            "salary": find_salary(block, draft),
            "deadline": find_deadline(block, draft),
            "checked": checked_match.group(1) if checked_match else "",
            "url": url,
        })
    return entries


def parse_date(entry: dict) -> datetime | None:
    """「2026/08/10（記録漏れのため本日追記）」のような注記付きでも日付部分を拾う。"""
    match = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", entry["date"])
    if not match:
        return None
    try:
        return datetime(*(int(g) for g in match.groups()))
    except ValueError:
        return None


def sort_key(entry: dict) -> datetime:
    return parse_date(entry) or datetime.min


def is_expired(entry: dict, now: datetime) -> bool:
    """応募締切を過ぎたか、取得日時からMAX_AGE_DAYSを超えたら掲載終了とみなす。

    jleague-jobsスキルの生存確認（クローズ明示検知）をすり抜けた
    「ページは残るが実質期限切れ」求人を落とすための保険。
    """
    posted = parse_date(entry)
    deadline = deadline_date(entry["deadline"], posted)
    if deadline and now.date() > deadline:
        return True
    if posted is None:
        return False
    return (now - posted).days > MAX_AGE_DAYS


def render_card(entry: dict) -> str:
    club = html.escape(entry["club"])
    role = html.escape(entry["role"])
    initial = html.escape(entry["club"][:1]) if entry["club"] else "⚽"
    tags = []
    if entry["employment"]:
        tags.append(html.escape(entry["employment"]))
    if entry["location"]:
        tags.append(html.escape(entry["location"]))
    if entry["company"] and entry["company"] != entry["club"]:
        tags.append(html.escape(entry["company"]))
    tags_html = "".join(f'<span class="tag">{t}</span>' for t in tags)
    dates = []
    if entry["date"]:
        dates.append(f'{html.escape(entry["date"])} 掲載')
    if entry["checked"]:
        dates.append(f'{html.escape(entry["checked"])} 募集を確認')
    date_html = f'<span class="date">{"・".join(dates)}</span>' if dates else ""

    link_html = ""
    if entry["url"]:
        safe_url = html.escape(entry["url"], quote=True)
        job_name = html.escape(entry["club"] + "｜" + entry["role"], quote=True)
        link_html = f'<a class="btn" href="{safe_url}" target="_blank" rel="noopener noreferrer" data-track="job_apply_click" data-track-job-name="{job_name}">求人を見る<span class="btn-arrow" aria-hidden="true">→</span></a>'

    job_name_attr = html.escape(entry["club"] + "｜" + entry["role"], quote=True)
    prepare_html = (
        f'<a class="btn btn-outline" href="{PREPARE_NOTE_URL}" target="_blank" rel="noopener noreferrer"'
        f' data-track="note_cta_click" data-track-cta-position="card-prepare" data-track-job-name="{job_name_attr}">'
        '応募前に読む：書類選考突破マニュアル</a>'
    )
    next_html = render_next_links(job_name_attr)

    return f"""
    <li class="card" id="{html.escape(entry["slug"], quote=True)}">
      <div class="card-head">
        <span class="badge" aria-hidden="true">{initial}</span>
        <div class="card-head-text">
          <span class="club">{club}</span>
          {date_html}
        </div>
      </div>
      <h2 class="role">{role}</h2>
      <div class="tags">{tags_html}</div>
      <dl class="facts">
        <div><dt>給与</dt><dd>{html.escape(entry["salary"] or UNKNOWN)}</dd></div>
        <div><dt>応募締切</dt><dd>{html.escape(deadline_label(entry))}</dd></div>
      </dl>
      <div class="card-actions">
        {link_html}
        {prepare_html}
      </div>
      {next_html}
    </li>"""


def render_next_links(job_name_attr: str) -> str:
    """応募ボタンの下に置く2行の案内（無料の面接記事・LINE）。"""
    links = [
        (INTERVIEW_NOTE_URL, "note_cta_click", "card-interview", "next-icon", "✎",
         "面接で見られていること", "落ちた直後のメモ4枚・無料"),
        (LINE_ADD_URL, "line_cta_click", "card-line", "next-icon next-icon-line", "✓",
         "新着をLINEで受け取る", "月1回・無料"),
    ]
    rows = "".join(f"""
        <a class="next-link" href="{url}" target="_blank" rel="noopener noreferrer" data-track="{event}" data-track-cta-position="{position}" data-track-job-name="{job_name_attr}">
          <span class="{icon_class}" aria-hidden="true">{icon}</span>
          <span class="next-text"><b>{title}</b><small>{note}</small></span>
          <span class="next-arrow" aria-hidden="true">›</span>
        </a>""" for url, event, position, icon_class, icon, title, note in links)
    return f"""<div class="next-links">{rows}
      </div>"""


def render_summary(entries: list[dict], updated_on: str) -> str:
    """ページ冒頭の一覧表。検索やAIが要点をそのまま拾えるよう、文と表で先に答えを出す。"""
    if not entries:
        return ""
    clubs = len({e["club"] for e in entries})
    rows = []
    for e in entries:
        job_name = html.escape(e["club"] + "｜" + e["role"], quote=True)
        rows.append(f"""
      <tr>
        <th scope="row"><a href="#{html.escape(e["slug"], quote=True)}" data-track="summary_job_click" data-track-job-name="{job_name}">{html.escape(e["club"])}</a></th>
        <td class="s-role">{html.escape(e["role"])}</td>
        <td data-label="雇用形態">{html.escape(e["employment"] or UNKNOWN)}</td>
        <td data-label="勤務地">{html.escape(e["location"] or UNKNOWN)}</td>
        <td data-label="給与">{html.escape(e["salary"] or UNKNOWN)}</td>
        <td data-label="応募締切">{html.escape(deadline_label(e))}</td>
      </tr>""")
    return f"""
  <section class="summary">
    <p>{html.escape(updated_on)}時点で、ジョブサカが掲載しているJリーグクラブのフロントスタッフ求人は{clubs}クラブ・{len(entries)}件です。</p>
    <details>
    <summary>給与・勤務地・締切の早見表を開く</summary>
    <table>
      <thead><tr><th scope="col">クラブ</th><th scope="col">職種</th><th scope="col">雇用形態</th><th scope="col">勤務地</th><th scope="col">給与</th><th scope="col">応募締切</th></tr></thead>
      <tbody>{"".join(rows)}
      </tbody>
    </table>
    <p class="summary-note">クラブの公式発表や転職サイトの募集情報をもとに、週2回更新しています。締切前に募集が終わることもあるため、応募前に募集要項をご確認ください。</p>
    </details>
  </section>"""


def render_sitemap(updated_on: str) -> str:
    """検索エンジン向けのサイトマップ。noindex の診断ページ（/shindan/）は載せない。"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{PAGE_URL}</loc><lastmod>{updated_on}</lastmod></url>
  <url><loc>{LINE_ADD_URL}</loc></url>
</urlset>
"""


def render_inline_cta(position: str) -> str:
    """求人カードの途中に差し込むCTA。

    フッターの大きい専用セクション（cta-block）だけがGA4実測でクリックされており、
    小さく控えめな見た目のCTAは0クリックだった（2026-08-11〜09-15・140表示）。
    見た目を弱めず、フッターと同じ「価格を見せる大きいボタン」に統一する。
    """
    return f"""
    <li class="cta-inline">
      <div class="cta-block">
        <h2>応募の前に、準備を。</h2>
        <p>現役のJリーグクラブスタッフが、<strong>応募する側と採用する側の両方</strong>を見てきた視点で書いた6本セットです。</p>
        <p class="price"><span class="price-was">単品合計 4,070円</span> <span class="price-arrow">→</span> <strong>2,980円</strong></p>
        <a class="btn" href="{NOTE_SET_URL}" target="_blank" rel="noopener noreferrer" data-track="note_cta_click" data-track-cta-position="{position}">Jリーグ転職 完全攻略セットを見る<span class="btn-arrow" aria-hidden="true">→</span></a>
      </div>
    </li>"""


def render_footer_cta() -> str:
    """求人を見終わったあとの本命CTA。noteセットとLINE登録の2本立て。"""
    return f"""
<section class="cta" id="footer-cta-section">
  <div class="cta-block">
    <h2>応募の前に、準備を。</h2>
    <p>現役のJリーグクラブスタッフが、<strong>応募する側と採用する側の両方</strong>を見てきた視点で書いた6本セットです。
    書類選考の突破法、面接で聞かれる30の質問、志望動機の作り方、求人の探し方まで。</p>
    <p class="price"><span class="price-was">単品合計 4,070円</span> <span class="price-arrow">→</span> <strong>2,980円</strong></p>
    <a class="btn" href="{NOTE_SET_URL}" target="_blank" rel="noopener noreferrer" data-track="note_cta_click" data-track-cta-position="footer-cta">Jリーグ転職 完全攻略セットを見る<span class="btn-arrow" aria-hidden="true">→</span></a>
  </div>
  <div class="cta-block">
    <h2>求人情報を、LINEでも</h2>
    <p>求人一覧ページはリッチメニューからいつでも開けます。
    月1回、その時点の新着求人をまとめてお届けするほか、
    登録特典として、友だち限定の<strong>クラブ職種診断</strong>（10問・約2分）をお送りしています。
    6つの職種のうち、どれが向いているかがわかります。</p>
    <a class="btn btn-line" href="{LINE_ADD_URL}" target="_blank" rel="noopener noreferrer" data-track="line_cta_click" data-track-cta-position="footer-cta">LINEで受け取る<span class="btn-arrow" aria-hidden="true">→</span></a>
  </div>
  <div class="cta-block">
    <h2>まずは診断だけ、試してみる</h2>
    <p>Jリーグクラブのフロント6職種のうち、あなたに向いているのはどれか。
    10問・約2分で診断できます。LINE登録は不要です。</p>
    <a class="btn" href="{SHINDAN_URL}" target="_blank" rel="noopener noreferrer" data-track="shindan_cta_click" data-track-cta-position="footer-cta">クラブ職種診断をやってみる<span class="btn-arrow" aria-hidden="true">→</span></a>
  </div>
</section>"""


def render_html(entries: list[dict], updated_at: str) -> str:
    count = len(entries)
    updated_on = updated_at.split(" ")[0]
    detail = f"{updated_on}更新・{count}件" if entries else f"{updated_on}更新"
    title = f"いま募集中のJクラブ求人一覧（{detail}）｜ジョブサカ"
    clubs = "、".join(dict.fromkeys(e["club"] for e in entries[:5]))
    description = "Jリーグクラブのフロントスタッフ求人を、給与・勤務地・応募締切つきで一覧にしています。週2回更新。"
    if clubs:
        description += f"掲載中：{clubs}{'など' if count > 5 else ''}。"
    title = html.escape(title, quote=True)
    description = html.escape(description, quote=True)
    if entries:
        parts = []
        for i, e in enumerate(entries):
            parts.append(render_card(e))
            position = INLINE_CTA_POSITIONS.get(i + 1)
            if position and count > i + 2:
                parts.append(render_inline_cta(position))
        list_html = f'<ul class="cards">{"".join(parts)}</ul>'
    else:
        list_html = (
            '<div class="empty">'
            '<div class="empty-icon">⚽</div>'
            '<p>現在掲載中の求人はありません。<br>来週の更新をお待ちください。</p>'
            '</div>'
        )
    count_badge = (
        f'<span class="count"><strong>{count}</strong> 件掲載中</span>' if entries else ""
    )

    analytics_head = render_analytics_head()
    tracking_script = render_tracking_script()
    analytics_note = (
        '<p class="footer-note">このサイトはアクセス解析にGoogleアナリティクスを利用しています。</p>'
        if GA_MEASUREMENT_ID else ""
    )

    return f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{PAGE_URL}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{PAGE_URL}">
<meta property="og:type" content="website">
{analytics_head}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@700;800&family=Zen+Kaku+Gothic+New:wght@400;500;700;900&display=swap" rel="stylesheet">
<style>
  :root {{
    color-scheme: light dark;
    --bg: #eef1ee;
    --card-bg: #ffffff;
    --text: #14201a;
    --muted: #667a70;
    --accent: #0a7a41;
    --accent-2: #16b45f;
    --accent-ink: #ffffff;
    --tag-bg: #eaf3ee;
    --tag-text: #3c6b52;
    --border: #e4e9e5;
    --shadow: 0 6px 22px rgba(16, 54, 34, 0.08);
    --shadow-hover: 0 14px 34px rgba(16, 54, 34, 0.16);
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0d1210;
      --card-bg: #161d19;
      --text: #eef3ef;
      --muted: #8fa398;
      --accent: #2ecc71;
      --accent-2: #34e07f;
      --accent-ink: #05130b;
      --tag-bg: #1e2823;
      --tag-text: #8fd6ab;
      --border: #26312b;
      --shadow: 0 6px 22px rgba(0, 0, 0, 0.4);
      --shadow-hover: 0 14px 34px rgba(0, 0, 0, 0.55);
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: "Zen Kaku Gothic New", -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Noto Sans JP", sans-serif;
    line-height: 1.65;
    -webkit-font-smoothing: antialiased;
  }}

  /* ===== Hero ===== */
  .hero {{
    position: relative;
    overflow: hidden;
    padding: 52px 20px 64px;
    text-align: center;
    color: #fff;
    background:
      radial-gradient(1200px 260px at 50% -60px, rgba(255,255,255,0.18), transparent 70%),
      linear-gradient(135deg, #063d23 0%, #0a7a41 55%, #12a555 100%);
  }}
  .hero::before {{
    content: "";
    position: absolute;
    inset: 0;
    background-image: repeating-linear-gradient(
      90deg,
      rgba(255,255,255,0.05) 0 40px,
      rgba(255,255,255,0) 40px 80px
    );
    pointer-events: none;
  }}
  .hero::after {{
    content: "";
    position: absolute;
    left: 0; right: 0; bottom: -1px;
    height: 34px;
    background: var(--bg);
    border-radius: 50% 50% 0 0 / 100% 100% 0 0;
  }}
  .hero-inner {{ position: relative; z-index: 1; }}
  .brand {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 0.8rem;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    padding: 6px 14px;
    border-radius: 999px;
    background: rgba(255,255,255,0.14);
    border: 1px solid rgba(255,255,255,0.28);
    backdrop-filter: blur(4px);
  }}
  .hero h1 {{
    margin: 18px 0 10px;
    font-size: clamp(1.7rem, 6vw, 2.4rem);
    font-weight: 900;
    letter-spacing: 0.01em;
    line-height: 1.25;
  }}
  .hero .sub {{
    margin: 0 auto;
    max-width: 30em;
    text-wrap: balance;
    font-size: 0.9rem;
    color: rgba(255,255,255,0.86);
  }}
  .hero-meta {{
    margin-top: 20px;
    display: inline-flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    justify-content: center;
  }}
  .count {{
    display: inline-flex;
    align-items: baseline;
    gap: 5px;
    padding: 7px 16px;
    border-radius: 999px;
    background: #fff;
    color: var(--accent);
    font-size: 0.82rem;
    font-weight: 700;
    box-shadow: 0 4px 14px rgba(0,0,0,0.18);
  }}
  .count strong {{
    font-family: "Montserrat", sans-serif;
    font-size: 1.15rem;
    line-height: 1;
  }}
  .updated {{
    font-size: 0.76rem;
    color: rgba(255,255,255,0.8);
  }}

  /* ===== Layout ===== */
  main {{
    max-width: 660px;
    margin: 0 auto;
    padding: 6px 16px 20px;
  }}
  .cards {{
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}

  /* ===== Summary table ===== */
  .summary {{
    margin-bottom: 18px;
    padding: 20px;
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 18px;
    box-shadow: var(--shadow);
  }}
  .summary p {{ margin: 0 0 8px; font-size: 0.86rem; }}
  .summary summary {{ cursor: pointer; font-weight: 700; font-size: 0.88rem; color: var(--accent); }}
  .summary details[open] summary {{ margin-bottom: 12px; }}
  .summary .summary-note {{ margin: 12px 0 0; font-size: 0.74rem; color: var(--muted); }}
  .summary table {{ width: 100%; border-collapse: collapse; font-size: 0.8rem; }}
  .summary thead {{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }}
  .summary tr {{ display: block; padding: 10px 0; border-top: 1px solid var(--border); }}
  .summary tbody th {{ display: block; text-align: left; font-size: 0.88rem; }}
  .summary th a {{ color: var(--accent); }}
  .summary td {{ display: inline; color: var(--muted); }}
  .summary td.s-role {{ display: block; color: var(--text); font-weight: 500; }}
  .summary td[data-label]::before {{ content: attr(data-label) "："; }}
  .summary td[data-label]:not(:last-child)::after {{ content: "　"; }}

  /* ===== Card ===== */
  .card {{
    position: relative;
    scroll-margin-top: 18px;
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 18px;
    padding: 20px 20px 20px 24px;
    box-shadow: var(--shadow);
    overflow: hidden;
    transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
  }}
  .card::before {{
    content: "";
    position: absolute;
    left: 0; top: 0; bottom: 0;
    width: 5px;
    background: linear-gradient(180deg, var(--accent-2), var(--accent));
  }}
  .card:hover {{
    transform: translateY(-3px);
    box-shadow: var(--shadow-hover);
    border-color: color-mix(in srgb, var(--accent) 40%, var(--border));
  }}
  .card-head {{
    display: flex;
    align-items: center;
    gap: 12px;
  }}
  .badge {{
    flex: none;
    width: 42px;
    height: 42px;
    border-radius: 12px;
    display: grid;
    place-items: center;
    font-weight: 900;
    font-size: 1.2rem;
    color: var(--accent-ink);
    background: linear-gradient(135deg, var(--accent-2), var(--accent));
    box-shadow: 0 4px 12px rgba(10, 122, 65, 0.28);
  }}
  .card-head-text {{
    min-width: 0;
    display: flex;
    flex-direction: column;
  }}
  .club {{
    font-weight: 700;
    color: var(--accent);
    font-size: 0.92rem;
  }}
  .date {{
    font-size: 0.74rem;
    color: var(--muted);
  }}
  .role {{
    margin: 14px 0 0;
    font-size: 1.12rem;
    font-weight: 700;
    line-height: 1.45;
    letter-spacing: 0.005em;
  }}
  .tags {{
    margin-top: 12px;
    display: flex;
    flex-wrap: wrap;
    gap: 7px;
  }}
  .tag {{
    background: var(--tag-bg);
    color: var(--tag-text);
    font-size: 0.75rem;
    font-weight: 500;
    padding: 4px 11px;
    border-radius: 999px;
  }}
  .facts {{ margin: 14px 0 0; font-size: 0.84rem; }}
  .facts div {{ display: flex; gap: 10px; }}
  .facts dt {{ flex: none; width: 5em; color: var(--muted); }}
  .facts dd {{ margin: 0; }}
  .btn {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-top: 16px;
    padding: 10px 20px;
    border-radius: 999px;
    background: linear-gradient(135deg, var(--accent-2), var(--accent));
    color: var(--accent-ink);
    font-weight: 700;
    font-size: 0.86rem;
    text-decoration: none;
    box-shadow: 0 6px 16px rgba(10, 122, 65, 0.26);
    transition: transform 0.15s ease, box-shadow 0.15s ease;
  }}
  .btn:hover {{
    transform: translateY(-1px);
    box-shadow: 0 10px 22px rgba(10, 122, 65, 0.34);
  }}
  .btn-outline {{
    background: transparent;
    color: var(--accent);
    border: 1.5px solid var(--accent);
    box-shadow: none;
    padding: 8.5px 16px;
  }}
  .btn-outline:hover {{ box-shadow: 0 6px 16px rgba(10, 122, 65, 0.18); }}
  .btn-arrow {{ transition: transform 0.15s ease; }}
  .btn:hover .btn-arrow {{ transform: translateX(3px); }}
  .card-actions {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px 16px;
  }}
  .next-links {{
    margin: 16px 0 -8px;
    border-top: 1px solid var(--border);
  }}
  .next-link {{
    display: flex;
    align-items: center;
    gap: 12px;
    min-height: 52px;
    padding: 8px 2px;
    color: var(--text);
    text-decoration: none;
  }}
  .next-link + .next-link {{ border-top: 1px solid var(--border); }}
  .next-link:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  .next-icon {{
    flex: none;
    width: 30px;
    height: 30px;
    border-radius: 9px;
    display: grid;
    place-items: center;
    font-size: 0.85rem;
    font-weight: 700;
    background: var(--tag-bg);
    color: var(--tag-text);
  }}
  .next-icon-line {{ background: #06c755; color: #ffffff; }}
  .next-text {{ flex: 1; min-width: 0; line-height: 1.4; }}
  .next-text b {{ display: block; font-size: 0.88rem; font-weight: 700; }}
  .next-text small {{ font-size: 0.75rem; color: var(--muted); }}
  .next-arrow {{ color: var(--muted); font-size: 1.2rem; }}

  /* ===== CTA ===== */
  .btn-line {{
    background: #06c755;
    color: #ffffff;
    box-shadow: 0 6px 16px rgba(6, 199, 85, 0.28);
  }}
  .btn-line:hover {{ box-shadow: 0 10px 22px rgba(6, 199, 85, 0.36); }}
  .cta-inline {{
    list-style: none;
  }}
  .cta-inline .cta-block {{
    margin: 0;
  }}
  .cta {{
    margin-top: 28px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}
  .cta-block {{
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 18px;
    padding: 24px 22px;
    box-shadow: var(--shadow);
  }}
  .cta-block h2 {{
    margin: 0 0 10px;
    font-size: 1.12rem;
    font-weight: 700;
  }}
  .cta-block p {{
    margin: 0 0 12px;
    font-size: 0.88rem;
    color: var(--muted);
  }}
  .cta-block strong {{ color: var(--text); }}
  .price {{
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .price-was {{
    color: var(--muted);
    text-decoration: line-through;
    font-size: 0.85rem;
  }}
  .price-arrow {{ color: var(--muted); }}
  .price strong {{
    font-family: "Montserrat", sans-serif;
    font-size: 1.5rem;
    color: var(--accent);
  }}

  /* ===== Empty ===== */
  .empty {{
    text-align: center;
    color: var(--muted);
    padding: 48px 20px;
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 18px;
    box-shadow: var(--shadow);
  }}
  .empty-icon {{ font-size: 2.4rem; margin-bottom: 8px; }}
  .empty p {{ margin: 0; }}

  /* ===== Footer ===== */
  footer {{
    text-align: center;
    padding: 8px 16px 48px;
    color: var(--muted);
    font-size: 0.8rem;
  }}
  .footer-brand {{
    font-weight: 700;
    color: var(--text);
  }}
  .footer-tagline {{ margin: 4px 0 0; }}
  .footer-note {{
    margin: 14px 0 0;
    font-size: 0.72rem;
    color: var(--muted);
    opacity: 0.85;
  }}
  .footer-links {{ margin: 10px 0 0; }}
  .footer-links a {{ color: var(--accent); }}

  @media (prefers-reduced-motion: reduce) {{
    * {{ transition: none !important; }}
  }}
</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <span class="brand">⚽ ジョブサカ</span>
    <h1>いま募集中のJクラブ求人一覧</h1>
    <p class="sub">Jリーグクラブのフロントスタッフ求人をまとめ、毎週 月・木に更新しています。</p>
    <div class="hero-meta">
      {count_badge}
      <span class="updated">最終更新：{html.escape(updated_at)}</span>
    </div>
  </div>
</header>
<main>
  {render_summary(entries, updated_on)}
  {list_html}
  {render_footer_cta()}
</main>
<footer>
  <p class="footer-brand">ジョブサカ</p>
  <p class="footer-tagline">Jリーグ・スポーツビジネス界への転職を目指すすべての人へ</p>
  <p class="footer-links"><a href="{NOTE_SET_URL}" target="_blank" rel="noopener noreferrer" data-track="note_cta_click" data-track-cta-position="footer-link">note</a>
   ・<a href="{LINE_ADD_URL}" target="_blank" rel="noopener noreferrer" data-track="line_cta_click" data-track-cta-position="footer-link">公式LINE</a></p>
  {analytics_note}
</footer>
{tracking_script}
</body>
</html>
"""


def main() -> None:
    text = SOURCE.read_text(encoding="utf-8") if SOURCE.exists() else ""
    entries = parse_entries(text)

    now = datetime.now(JST).replace(tzinfo=None)
    before = len(entries)
    entries = [e for e in entries if not is_expired(e, now)]
    expired_count = before - len(entries)

    entries.sort(key=sort_key, reverse=True)
    entries = entries[:MAX_ENTRIES]

    updated_at = now.strftime("%Y年%m月%d日 %H:%M")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render_html(entries, updated_at), encoding="utf-8")
    SITEMAP.write_text(render_sitemap(now.strftime("%Y-%m-%d")), encoding="utf-8")
    print(f"{len(entries)}件の求人でページを更新しました（{OUTPUT}、{SITEMAP}）")
    if expired_count:
        print(f"締切超過または取得から{MAX_AGE_DAYS}日超のため{expired_count}件を掲載終了扱いで除外しました")


if __name__ == "__main__":
    main()
