"""Weekly numbers report for Telegram (growth plan, 2026-12-05): which posts strangers forwarded, saved and followed from.

Run by poll.py on Sunday evenings (and by `python bot/poll.py --weekly`). Needs instagram_manage_insights on IG_ACCESS_TOKEN.
"Sends per reach" = shares / accounts reached: Instagram's head calls it a key number for reaching people who don't follow you.
"""
import datetime, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
from publish import call, ids  # noqa: E402  (Graph API helper; never prints the token)

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
REEL_METRICS = ["reach", "views", "likes", "comments", "shares", "saved", "ig_reels_avg_watch_time"]
FEED_METRICS = ["reach", "views", "likes", "comments", "shares", "saved", "follows", "profile_visits"]


def _value(entry):
    v = entry.get("values") or [{}]
    return entry.get("total_value", {}).get("value", v[0].get("value", 0)) or 0


def insights(media_id, metrics):
    """{metric: number}; metrics Instagram doesn't offer for this post are left out instead of failing the report."""
    try:
        data = call("GET", f"{media_id}/insights", {"metric": ",".join(metrics)}).get("data", [])
        return {e["name"]: _value(e) for e in data}
    except SystemExit:
        out = {}
        for m in metrics:
            try:
                for e in call("GET", f"{media_id}/insights", {"metric": m}).get("data", []):
                    out[e["name"]] = _value(e)
            except SystemExit:
                pass
        return out


def kind(m):
    if m.get("media_product_type") == "REELS":
        return "Reel"
    return "Carousel" if m.get("media_type") == "CAROUSEL_ALBUM" else "Image"


def title(m, n=55):
    line = ((m.get("caption") or "").strip().splitlines() or [""])[0]
    line = line.replace("🚨 LEAK:", "Leak:").strip()
    return line if len(line) <= n else line[: n - 1].rstrip() + "…"


def report(state, days=7):
    """Returns the Telegram text and updates state["weekly"] (followers last time) in place."""
    ig = ids()["instagram_business_account"]
    acct = call("GET", ig["id"], {"fields": "followers_count,media_count"})
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    media = call("GET", f"{ig['id']}/media", {"fields": "id,caption,media_type,media_product_type,permalink,timestamp",
                                              "limit": "60"}).get("data", [])
    posts = []
    for m in media:
        when = datetime.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
        if when < since:
            continue
        k = kind(m)
        st = insights(m["id"], REEL_METRICS if k == "Reel" else FEED_METRICS)
        reach = st.get("reach", 0)
        posts.append({"kind": k, "title": title(m), "link": m.get("permalink", ""), "when": when, **st,
                      "spr": (st.get("shares", 0) / reach) if reach else 0.0})
    start = (datetime.datetime.now(IST) - datetime.timedelta(days=days - 1)).strftime("%d %b")
    end = datetime.datetime.now(IST).strftime("%d %b")
    prev = (state.get("weekly") or {}).get("followers")
    fol = acct.get("followers_count", 0)
    delta = f" ({fol - prev:+d} since last report)" if prev is not None else ""
    lines = [f"📊 Weekly report · {start} to {end}", f"👥 Followers: {fol:,}{delta}"]
    if not posts:
        lines.append("No posts in the last 7 days.")
    else:
        tot = {k: sum(p.get(k, 0) for p in posts) for k in ("reach", "shares", "saved", "follows", "views")}
        spr = tot["shares"] / tot["reach"] if tot["reach"] else 0
        lines += [f"📮 {len(posts)} posts · reach {tot['reach']:,} · views {tot['views']:,} · shares {tot['shares']:,} · "
                  f"saves {tot['saved']:,}" + (f" · follows from posts {tot['follows']:,}" if tot["follows"] else ""),
                  f"📨 Sends per reach: {spr:.1%} (shares ÷ reach, the number that brings in new people)"]

        def row(i, p):
            extra = f" · avg watch {p['ig_reels_avg_watch_time'] / 1000:.0f}s" if p.get("ig_reels_avg_watch_time") else ""
            extra += f" · follows {p['follows']}" if p.get("follows") else ""
            return (f"{i}. {p['kind']} · {p['title']}\n   reach {p.get('reach', 0):,} · shares {p.get('shares', 0)} "
                    f"({p['spr']:.1%}) · saves {p.get('saved', 0)}{extra}\n   {p['link']}")
        ranked = sorted(posts, key=lambda p: (p["spr"], p.get("saved", 0), p.get("reach", 0)), reverse=True)
        lines += ["", "🏆 Most forwarded:"] + [row(i, p) for i, p in enumerate(ranked[:5], 1)]
        if len(ranked) > 8:
            lines += ["", "🔻 Least forwarded:"] + [row(i, p) for i, p in enumerate(ranked[-3:], 1)]
        by_kind = {}
        for p in posts:
            by_kind.setdefault(p["kind"], []).append(p.get("reach", 0))
        lines += ["", "Average reach: " + " · ".join(f"{k} {sum(v) / len(v):,.0f}" for k, v in sorted(by_kind.items()))]
        lines += ["💡 Next week: more stories like the top ones, fewer like the bottom ones."]
    state["weekly"] = {"followers": fol, "sent": datetime.datetime.now(IST).isoformat(),
                       "week": datetime.datetime.now(IST).strftime("%G-W%V")}
    return "\n".join(lines)


if __name__ == "__main__":  # print the report without sending (for a test run)
    print(report({}))
