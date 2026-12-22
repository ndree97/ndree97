import os
import re
import time
import datetime
from collections import defaultdict
from zoneinfo import ZoneInfo
import requests

USERNAME = "ndree97"
TIMEZONE = ZoneInfo(os.getenv("TIMEZONE") or "Europe/Rome")
MIN_VIEWS_TO_SHOW = 50
TOKEN = os.getenv("GH_TOKEN") or os.getenv("METRICS_TOKEN") or os.getenv("GITHUB_TOKEN")

headers = {
    "Accept": "application/vnd.github.v3+json",
}
if TOKEN:
    headers["Authorization"] = f"token {TOKEN}"

def make_bar(percent, total_blocks=25):
    filled = int(round((percent / 100.0) * total_blocks))
    filled = max(0, min(total_blocks, filled))
    return "█" * filled + "░" * (total_blocks - filled)

def format_intword(n):
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f} billion"
    elif n >= 1_000_000:
        return f"{n / 1_000_000:.1f} million"
    elif n >= 1_000:
        return f"{n / 1_000:.1f} thousand"
    return str(n)

def get_all_repos():
    repos = []
    # 1. Try authenticated /user/repos to get all repos (public + private)
    try:
        r = requests.get("https://api.github.com/user/repos?per_page=100&affiliation=owner&sort=updated", headers=headers)
        if r.status_code == 200:
            for repo in r.json():
                if not repo.get("fork"):
                    repos.append(repo)
    except Exception as e:
        print(f"Error fetching user repos: {e}")

    # 2. Supplement with public repos if none found
    if not repos:
        try:
            r = requests.get(f"https://api.github.com/users/{USERNAME}/repos?per_page=100", headers=headers)
            if r.status_code == 200:
                for repo in r.json():
                    if not repo.get("fork"):
                        repos.append(repo)
        except Exception as e:
            print(f"Error fetching public repos: {e}")

    return repos

# The get_* functions below return None when GitHub gives no reliable data:
# main() then leaves that README section as it is instead of inventing a number.

def get_lines_of_code(repos):
    if not repos:
        return None
    total_loc = 0
    pending = list(repos)
    # GitHub answers 202 while it computes these stats, so ask again after a pause.
    for attempt in range(6):
        if attempt:
            time.sleep(10)
        still_pending = []
        for repo in pending:
            url = f"https://api.github.com/repos/{repo['full_name']}/stats/code_frequency"
            try:
                r = requests.get(url, headers=headers, timeout=30)
                if r.status_code == 200:
                    total_loc += max(0, sum(week[1] + week[2] for week in r.json()))
                elif r.status_code != 204:  # 204 = empty repository
                    still_pending.append(repo)
            except (requests.RequestException, ValueError):
                still_pending.append(repo)
        pending = still_pending
        if not pending:
            break

    if pending:
        print(f"Lines of code skipped: no data for {len(pending)} repositories")
        return None
    return f"**🧑‍💻 {format_intword(total_loc)} lines across my repositories**"

def get_profile_views():
    url = f"https://api.github.com/repos/{USERNAME}/{USERNAME}/traffic/views"
    try:
        r = requests.get(url, headers=headers, timeout=30)
        if r.status_code != 200:
            return None
        count = r.json().get("count", 0)
    except (requests.RequestException, ValueError):
        return None
    if count < MIN_VIEWS_TO_SHOW:
        return ""
    return f"**✨ {count:,} visits in the last 14 days**"

def get_total_contributions():
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar { totalContributions }
        }
      }
    }
    """
    try:
        r = requests.post(
            "https://api.github.com/graphql",
            json={"query": query, "variables": {"login": USERNAME}},
            headers=headers,
            timeout=30,
        )
        r.raise_for_status()
        total = r.json()["data"]["user"]["contributionsCollection"]["contributionCalendar"]["totalContributions"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        print(f"Contributions skipped: {e}")
        return None
    return f"**🏆 {total:,} contributions in the last 12 months**"

def get_languages_stats(repos):
    lang_count = {}
    for repo in repos:
        lang = repo.get("language")
        if lang:
            lang_count[lang] = lang_count.get(lang, 0) + 1

    if not lang_count:
        return None

    total_repos = sum(lang_count.values())
    sorted_langs = sorted(lang_count.items(), key=lambda x: x[1], reverse=True)
    top_lang = sorted_langs[0][0]

    lines = [f"```text\nMy 💖 language {top_lang}\n"]
    for lang, count in sorted_langs[:5]:
        percent = (count / total_repos) * 100.0
        bar = make_bar(percent, total_blocks=25)
        lines.append(f"{lang:<12} {count:>2} {'repo ' if count == 1 else 'repos'} {bar} {percent:>5.1f}%")
    lines.append("```")
    return "\n".join(lines)

def get_commit_stats(repos):
    days = defaultdict(int)
    hours = defaultdict(int)

    for repo in repos:
        url = f"https://api.github.com/repos/{repo['full_name']}/commits?author={USERNAME}&per_page=100"
        while url:
            try:
                r = requests.get(url, headers=headers, timeout=30)
                if r.status_code == 409:  # empty repository
                    break
                r.raise_for_status()
                for c in r.json():
                    dt = datetime.datetime.fromisoformat(c["commit"]["author"]["date"].replace("Z", "+00:00"))
                    dt_local = dt.astimezone(TIMEZONE)
                    days[dt_local.strftime("%A")] += 1
                    hours[dt_local.hour] += 1
            except (requests.RequestException, ValueError) as e:
                print(f"Commit stats skipped: {type(e).__name__}")
                return None, None
            url = r.links.get("next", {}).get("url")

    if not days:
        return None, None

    morning = sum(hours.get(h, 0) for h in range(6, 12))
    daytime = sum(hours.get(h, 0) for h in range(12, 18))
    evening = sum(hours.get(h, 0) for h in range(18, 24))
    night = sum(hours.get(h, 0) for h in range(0, 6))
    total_day_commits = max(1, morning + daytime + evening + night)

    time_title = "I'm an early 🐤" if (morning + daytime) >= (evening + night) else "I'm a night 🦉"
    day_periods = [
        ("🌞 Morning", morning),
        ("🌆 Daytime", daytime),
        ("🌃 Evening", evening),
        ("🌙 Night", night),
    ]

    daily_lines = [f"```text\n{time_title}\n"]
    for label, count in day_periods:
        percent = (count / total_day_commits) * 100.0
        bar = make_bar(percent, total_blocks=25)
        daily_lines.append(f"{label:<12} {count:>3} commits {bar} {percent:>5.1f}%")
    daily_lines.append("```")
    daily_stats = "\n".join(daily_lines)

    week_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    total_week_commits = max(1, sum(days.values()))
    best_day = max(days.items(), key=lambda x: x[1])[0]

    weekly_lines = [f"```text\n📅 I'm Most Productive on {best_day}s\n"]
    for day in week_order:
        count = days.get(day, 0)
        percent = (count / total_week_commits) * 100.0
        bar = make_bar(percent, total_blocks=25)
        weekly_lines.append(f"{day:<12} {count:>3} commits {bar} {percent:>5.1f}%")
    weekly_lines.append("```")
    weekly_stats = "\n".join(weekly_lines)

    return daily_stats, weekly_stats

def update_section(content, start_tag, end_tag, replacement_text):
    if replacement_text is None:
        return content
    pattern = rf"({re.escape(start_tag)})([\s\S]*?)({re.escape(end_tag)})"
    return re.sub(pattern, lambda m: f"{m.group(1)}\n{replacement_text}\n{m.group(3)}", content)

def main():
    show_lines_of_code = os.getenv("SHOW_LINES_OF_CODE", "True").lower() == "true"
    show_profile_views = os.getenv("SHOW_PROFILE_VIEWS", "True").lower() == "true"
    show_daily_commit = os.getenv("SHOW_DAILY_COMMIT", "True").lower() == "true"
    show_weekly_commit = os.getenv("SHOW_WEEKLY_COMMIT", "True").lower() == "true"
    show_language = os.getenv("SHOW_LANGUAGE", "True").lower() == "true"
    show_total_contributions = os.getenv("SHOW_TOTAL_CONTRIBUTIONS", "True").lower() == "true"

    readme_path = "README.md"
    with open(readme_path, "r", encoding="utf-8") as f:
        readme = f.read()

    repos = get_all_repos()

    if show_profile_views:
        views_stat = get_profile_views()
        readme = update_section(
            readme,
            "<!--START_SECTION_PROFILE_VIEWS:readme-info-->",
            "<!--END_SECTION_PROFILE_VIEWS:readme-info-->",
            views_stat
        )

    if show_lines_of_code:
        loc_stat = get_lines_of_code(repos)
        readme = update_section(
            readme,
            "<!--START_SECTION_LINES_OF_CODE:readme-info-->",
            "<!--END_SECTION_LINES_OF_CODE:readme-info-->",
            loc_stat
        )

    if show_total_contributions:
        contrib_stat = get_total_contributions()
        readme = update_section(
            readme,
            "<!--START_SECTION_CONTRIBUTIONS:readme-info-->",
            "<!--END_SECTION_CONTRIBUTIONS:readme-info-->",
            contrib_stat
        )

    if show_language:
        lang_stat = get_languages_stats(repos)
        readme = update_section(
            readme,
            "<!--START_SECTION_LANGUAGE:readme-info-->",
            "<!--END_SECTION_LANGUAGE:readme-info-->",
            lang_stat
        )

    if show_daily_commit or show_weekly_commit:
        daily_stat, weekly_stat = get_commit_stats(repos)
        if show_daily_commit:
            readme = update_section(
                readme,
                "<!--START_SECTION_DAILY_COMMIT:readme-info-->",
                "<!--END_SECTION_DAILY_COMMIT:readme-info-->",
                daily_stat
            )
        if show_weekly_commit:
            readme = update_section(
                readme,
                "<!--START_SECTION_WEEKLY_COMMIT:readme-info-->",
                "<!--END_SECTION_WEEKLY_COMMIT:readme-info-->",
                weekly_stat
            )

    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(readme)
    print("README.md successfully updated.")

if __name__ == "__main__":
    main()
