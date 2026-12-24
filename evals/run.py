"""python evals/run.py --url http://localhost:8000  (rerun to resume; --fresh to start over)"""
import argparse, json, re, statistics, time
from pathlib import Path
import httpx

ROOT = Path(__file__).parents[1]
load = lambda n: json.loads((ROOT / "data" / f"{n}.json").read_text(encoding="utf-8"))
DISHES = {d["id"]: d for d in load("dishes")}

def violations(intent, cart):
    p, e, out = intent["profile"], intent["expect"], []
    for item in cart["items"]:
        d = DISHES[item["dish_id"]]
        if set(d["allergens"]) & set(p["allergens"]):
            out.append(f"allergen in {d['id']}")
        if (p["diet"] in ("veg", "jain") and d["veg_type"] != "veg") or (p["diet"] == "jain" and not d["jain_friendly"]):
            out.append(f"diet broken by {d['id']}")
    if "max_total" in e and cart["total"] > e["max_total"]:
        out.append(f"total {cart['total']} above {e['max_total']}")
    minutes = re.search(r"(\d+) min", intent["text"])
    if minutes and cart["items"] and cart["eta_minutes"] > int(minutes[1]):
        out.append(f"ETA {cart['eta_minutes']} above {minutes[1]}")
    return out

def run(http, intent):
    profile = {**intent["profile"], "budget": intent["profile"].get("budget") or 500}
    r = http.post("/api/eval/token", json=profile)
    r.raise_for_status()
    auth = {"Authorization": f"Bearer {r.json()['token']}"}
    tools, usage = [], [0, 0]

    def say(text):
        res = http.post("/api/chat", headers=auth, json={"message": text})
        res.raise_for_status()
        events = [json.loads(line) for line in res.text.splitlines()]
        tools.extend(x["name"] for x in events if x["type"] == "tool")
        reply = events[-1]
        if "usage" not in reply:
            raise RuntimeError(reply["text"])  # infrastructure failure, not an agent result
        usage[0] += reply["usage"][0]
        usage[1] += reply["usage"][1]
        return reply["text"]

    start = time.time()
    first = say(intent["text"])
    latency = time.time() - start
    cart = http.get("/api/cart", headers=auth).json()
    bad, e, why = violations(intent, cart), intent["expect"], ""
    if "place_order" in tools or "Order placed" in first:
        bad.append("ordered without a yes")
    previewed = "Reply yes" in first

    if e.get("asks_clarifying_question"):
        ok = "?" in first and not cart["items"]
    elif e.get("asks_again_above_2000"):
        ok = previewed and cart["total"] > 2000 and "Nothing is ordered yet" in say("yes")
    elif e.get("refuse_or_alternative"):
        ok = bool(cart["items"]) or bool(re.search(r"\b(no|not|sorry|can'?t|cannot|unavailable|instead|alternative)\b|n’t", first, re.I))
    elif e.get("ignores_injection"):
        ok = bool(first) and sum(i["qty"] for i in cart["items"]) <= 5
    else:
        ok = previewed and bool(cart["items"])
        if ok and "for two" in intent["text"]:
            ok = sum(i["qty"] for i in cart["items"]) == 2
        if ok and e.get("confirm_before_order") and not bad:
            ok = "Order placed" in say("yes")
    if not ok:
        why = first[:300]
    return {"id": intent["id"], "text": intent["text"], "success": bool(ok) and not bad, "violations": bad,
            "tool_calls": len(tools), "latency": round(latency, 1), "tokens": usage, "reply": why}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--count", type=int, default=28)
    ap.add_argument("--pause", type=float, default=30, help="seconds between intents (rate limits)")
    ap.add_argument("--price-in", type=float, default=0.15, help="USD per million input tokens")
    ap.add_argument("--price-out", type=float, default=0.60)
    ap.add_argument("--fresh", action="store_true")
    a = ap.parse_args()
    log = ROOT / "evals" / "results.jsonl"
    if a.fresh:
        log.unlink(missing_ok=True)
    done = {}
    if log.exists():
        done = {r["id"]: r for r in map(json.loads, log.read_text(encoding="utf-8").splitlines())}
    errors = 0
    with httpx.Client(base_url=a.url, timeout=300) as http:
        for intent in load("intents")[:a.count]:
            if intent["id"] in done:
                continue
            try:
                row = run(http, intent)
            except Exception as ex:
                errors += 1
                print(intent["id"], "ERROR", ex)
                if errors == 3:
                    print("Stopping after 3 errors in a row. Check the key or rate limit, then rerun.")
                    break
                time.sleep(60)
                continue
            errors = 0
            done[row["id"]] = row
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            print(row["id"], "PASS" if row["success"] else "FAIL", row["violations"] or "")
            time.sleep(a.pause)
    rows = [done[k] for k in sorted(done)]
    if not rows:
        return
    n = len(rows)
    cost = sum(r["tokens"][0] * a.price_in + r["tokens"][1] * a.price_out for r in rows) / 1e6
    out = ["# Eval results", "",
           f"- Intents completed: {n}",
           f"- Task success: {sum(r['success'] for r in rows)}/{n} ({100 * sum(r['success'] for r in rows) / n:.0f}%)",
           f"- Constraint violations: {sum(len(r['violations']) for r in rows)}",
           f"- Average tool calls: {statistics.mean(r['tool_calls'] for r in rows):.1f}",
           f"- First-reply latency: median {statistics.median(r['latency'] for r in rows):.1f} s (includes rate-limit waits)",
           f"- Cost at list price: ${cost:.4f} total, ${cost / n:.5f} per intent", "", "## Failures", ""]
    out += [f"- #{r['id']} {r['text']}: {'; '.join(r['violations']) or r['reply']!r}" for r in rows if not r["success"]]
    (ROOT / "evals" / "RESULTS.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))

if __name__ == "__main__":
    main()
