"""Read-only Instagram numbers dump: every post's reach, views, likes, shares, saves, follows and profile visits,
plus account totals (profile views, follows, reach split by followers / non-followers). Posts nothing, sends nothing.

Run by .github/workflows/insights.yml (prints a table, uploads insights.json). Needs instagram_manage_insights.
"""
import datetime, json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import publish  # noqa: E402  (Graph API helper; never prints the token)

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
MEDIA_METRICS = ["reach", "views", "likes", "comments", "shares", "saved", "total_interactions", "follows",
                 "profile_visits", "profile_activity", "ig_reels_avg_watch_time", "ig_reels_video_view_total_time"]
ACCOUNT_TOTALS = ["reach", "views", "accounts_engaged", "total_interactions", "likes", "comments", "shares", "saves",
                  "profile_views", "follows_and_unfollows", "profile_links_taps", "website_clicks"]


def safe(path, params):
    try:
        return publish.call("GET", path, params)
    except SystemExit as e:
        return {"error": str(e)[:300]}


def value(e):
    if "total_value" in e:
        tv = e["total_value"]
        if tv.get("breakdowns"):
            return {"total": tv.get("value"), "breakdown": {
                "/".join(r.get("dimension_values", [])): r.get("value")
                for b in tv["breakdowns"] for r in b.get("results", [])}}
        return tv.get("value", 0)
    v = e.get("values") or [{}]
    return v[0].get("value", 0)


def media_insights(mid):
    out, errors = {}, {}
    for m in MEDIA_METRICS:  # one at a time: a metric a post type lacks would fail the whole call
        r = safe(f"{mid}/insights", {"metric": m})
        if "error" in r:
            errors[m] = r["error"][:120]
        for e in r.get("data", []):
            out[e["name"]] = value(e)
    return out, errors


def account(ig_id, days):
    until = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    since = until - days * 86400
    out = {}
    for m in ACCOUNT_TOTALS:
        r = safe(f"{ig_id}/insights", {"metric": m, "period": "day", "metric_type": "total_value",
                                         "since": since, "until": until})
        out[m] = r.get("error") or [value(e) for e in r.get("data", [])]
    for m, bd in (("reach", "follow_type"), ("views", "follow_type"), ("follows_and_unfollows", "follow_type"),
                  ("total_interactions", "media_product_type"), ("profile_links_taps", "contact_button_type")):
        r = safe(f"{ig_id}/insights", {"metric": m, "period": "day", "metric_type": "total_value",
                                         "breakdown": bd, "since": since, "until": until})
        out[f"{m}_by_{bd}"] = r.get("error") or [value(e) for e in r.get("data", [])]
    r = safe(f"{ig_id}/insights", {"metric": "follower_count", "period": "day", "since": since, "until": until})
    out["follower_count_daily"] = r.get("error") or [
        (v.get("end_time"), v.get("value")) for e in r.get("data", []) for v in e.get("values", [])]
    return out


def main():
    days = int(os.environ.get("DAYS", "7") or 7)
    page = publish.ids()
    ig = page["instagram_business_account"]
    prof = safe(ig["id"], {"fields": "username,name,biography,website,followers_count,follows_count,media_count"})
    media = safe(f"{ig['id']}/media", {"fields": "id,caption,media_type,media_product_type,permalink,timestamp,"
                                                 "like_count,comments_count", "limit": "100"}).get("data", [])
    posts = []
    for m in media:
        st, errs = media_insights(m["id"])
        when = datetime.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone(IST)
        kind = "REEL" if m.get("media_product_type") == "REELS" else m.get("media_type")
        posts.append({"id": m["id"], "kind": kind, "when_ist": when.strftime("%a %d %b %H:%M"),
                      "link": m.get("permalink"), "caption": m.get("caption", ""), **st, "metric_errors": errs})
    acct = account(ig["id"], min(days, 30))
    data = {"profile": prof, "account": acct, "posts": posts,
            "generated": datetime.datetime.now(IST).isoformat()}
    json.dump(data, open("insights.json", "w"), indent=1, ensure_ascii=False)

    print("PROFILE", json.dumps(prof, ensure_ascii=False))
    print("ACCOUNT", json.dumps(acct, ensure_ascii=False))
    cols = ["reach", "views", "likes", "comments", "shares", "saved", "follows", "profile_visits",
            "ig_reels_avg_watch_time"]
    print("\nwhen_ist | kind | " + " | ".join(cols) + " | first line")
    for p in posts:
        first = (p["caption"].strip().splitlines() or [""])[0][:70]
        print(f"{p['when_ist']} | {p['kind']} | " + " | ".join(str(p.get(c, "-")) for c in cols) + f" | {first}")
    errs = {k for p in posts for k in p["metric_errors"]}
    if errs:
        print("\nMetrics Instagram refused for some posts:", ", ".join(sorted(errs)))
        print("Example:", next(p["metric_errors"] for p in posts if p["metric_errors"]))


if __name__ == "__main__":
    main()
