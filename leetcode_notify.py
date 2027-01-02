"""Posts to Discord when someone on the list solves a LeetCode problem."""
import json
import os
import sys
import time
import urllib.request

USERS = {
    "jckangsfw": "jc",
    "Jay512": "jay",
    "lanthaotran310": "hazen",
}

STATE_FILE = "state.json"
DAY = 12 * 60 * 60
COLORS = {"Easy": 0x00B8A3, "Medium": 0xFFC01E, "Hard": 0xFF375F}
USER_AGENT = "Mozilla/5.0 (leetcode-discord-notifier)"

RECENT_QUERY = """
query recent($username: String!, $limit: Int!) {
  recentAcSubmissionList(username: $username, limit: $limit) {
    id title titleSlug timestamp
  }
}"""
DIFFICULTY_QUERY = """
query difficulty($titleSlug: String!) {
  question(titleSlug: $titleSlug) { difficulty }
}"""


def post_json(url, payload):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "Referer": "https://leetcode.com/",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    return json.loads(body) if body else None


def leetcode(query, variables, attempts=4):
    payload = {"query": query, "variables": variables}
    for attempt in range(1, attempts + 1):
        try:
            result = post_json("https://leetcode.com/graphql/", payload)
            break
        except OSError as error:  # HTTP errors, timeouts, dropped connections
            code = getattr(error, "code", None)
            temporary = code is None or code == 429 or code >= 500
            if attempt == attempts or not temporary:
                raise RuntimeError(f"LeetCode: {error}") from error
            print(f"LeetCode: {error}; trying again")
            time.sleep(3 * attempt)
    if result.get("errors"):
        raise RuntimeError(result["errors"])
    return result["data"]


def recent_solves(username):
    data = leetcode(RECENT_QUERY, {"username": username, "limit": 20})
    solves = data["recentAcSubmissionList"]
    if solves is None:
        raise RuntimeError("no data returned; check the username")
    return sorted(solves, key=lambda s: int(s["timestamp"]))


def difficulty_of(slug):
    try:
        return leetcode(DIFFICULTY_QUERY, {"titleSlug": slug})["question"]["difficulty"]
    except Exception as error:
        print(f"Could not get difficulty for {slug}: {error}")
        return None


def send(webhook, payload):
    post_json(webhook, {**payload, "allowed_mentions": {"parse": []}})
    time.sleep(1)  # stay under Discord's rate limit


def ordinal(n):
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}" + {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def count_solves(solves):
    """Times each problem was solved; repeats within a day count once."""
    counts, counted_at = {}, {}
    for solve in solves:
        when, slug = int(solve["timestamp"]), solve["titleSlug"]
        if slug not in counted_at or when - counted_at[slug] >= DAY:
            counts[slug] = counts.get(slug, 0) + 1
            counted_at[slug] = when
    return counts


def check_user(webhook, username, name, state):
    solves = recent_solves(username)
    user = state.get(username)

    if user is None:
        # First run: remember old solves instead of posting them all.
        send(webhook, {"content": f"Now tracking **{name}** on LeetCode."})
        last = int(solves[-1]["timestamp"]) if solves else 0
        state[username] = {
            "last": last, "posted": {}, "counts": count_solves(solves)
        }
        return

    if "counts" not in user:  # progress saved by the earlier version
        user["counts"] = count_solves(
            [s for s in solves if int(s["timestamp"]) <= user["last"]]
        )

    for solve in solves:
        when, slug = int(solve["timestamp"]), solve["titleSlug"]
        if when <= user["last"]:
            continue
        # Resubmitting the same problem within a day is posted only once.
        if when - user["posted"].get(slug, 0) >= DAY:
            difficulty = difficulty_of(slug)
            label = f" ({difficulty})" if difficulty else ""
            times = user["counts"].get(slug, 0) + 1
            if times > 1:
                label += f" for the {ordinal(times)} time"
            send(webhook, {"embeds": [{
                "title": f"{name} solved {solve['title']}{label}",
                "url": f"https://leetcode.com/problems/{slug}/",
                "color": COLORS.get(difficulty, 0x5865F2),
            }]})
            user["posted"][slug] = when
            user["counts"][slug] = times
        user["last"] = when

    user["posted"] = {
        s: t for s, t in user["posted"].items() if user["last"] - t < DAY
    }


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        sys.exit("DISCORD_WEBHOOK_URL is missing. Add it as a repository secret.")

    state = {}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            state = json.load(f)

    failed = False
    for username, name in USERS.items():
        try:
            check_user(webhook, username, name, state)
            print(f"Checked {username}")
        except Exception as error:
            failed = True
            print(f"Failed for {username}: {error}")

    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
