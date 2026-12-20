#!/usr/bin/env python3
"""NLU Radar: checks NLU websites for new links, flags admission / vacant-seat
notices, alerts on Telegram, and rebuilds site/index.html (one combined feed)."""
import json, os, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser

# Official sites from the Consortium of NLUs member list (NLU Delhi added separately).
# Tip: swap a homepage for that NLU's notices/admissions page to cut noise.
SOURCES = [
    ("Consortium of NLUs (CLAT)", "https://consortiumofnlus.ac.in/"),
    ("NLSIU Bengaluru", "https://www.nls.ac.in/"),
    ("NALSAR Hyderabad", "https://www.nalsar.ac.in/"),
    ("NLIU Bhopal", "https://www.nliu.ac.in/"),
    ("WBNUJS Kolkata", "http://www.nujs.edu/"),
    ("NLU Jodhpur", "http://www.nlujodhpur.ac.in/"),
    ("HNLU Raipur", "https://www.hnlu.ac.in/"),
    ("GNLU Gandhinagar and Silvassa", "https://www.gnlu.ac.in/"),
    ("RMLNLU Lucknow", "https://www.rmlnlu.ac.in/"),
    ("RGNUL Patiala", "https://www.rgnul.ac.in/"),
    ("CNLU Patna", "http://www.cnlu.ac.in/"),
    ("NUALS Kochi", "https://www.nuals.ac.in/"),
    ("NLU Odisha", "http://www.nluo.ac.in/"),
    ("NUSRL Ranchi", "http://www.nusrlranchi.ac.in/"),
    ("NLUJA Assam", "https://www.nluassam.ac.in/"),
    ("DSNLU Visakhapatnam", "https://dsnlu.ac.in/"),
    ("TNNLU Tiruchirappalli", "https://tnnlu.ac.in/"),
    ("MNLU Mumbai", "https://mnlumumbai.edu.in/"),
    ("MNLU Nagpur", "http://www.nlunagpur.ac.in/"),
    ("MNLU Chh. Sambhajinagar", "https://www.mnlua.ac.in/"),
    ("HPNLU Shimla", "https://www.hpnlu.ac.in/"),
    ("MPDNLU Jabalpur", "https://www.mpdnlu.ac.in/"),
    ("DBRANLU Sonipat", "https://www.dbranlu.ac.in/"),
    ("NLU Tripura", "https://nlutripura.ac.in/"),
    ("RPNLU Prayagraj", "https://rpnlup.ac.in/"),
    ("IIULER Goa", "https://www.iiuler.edu.in/"),
    ("NLU Meghalaya", "https://www.nlumeg.ac.in/"),
    ("NLU Delhi (AILET)", "https://nludelhi.ac.in/"),
]
ALWAYS_HOT = {"Consortium of NLUs (CLAT)"}  # every new link here triggers an alert
HOT = re.compile(
    r"admission|vacan|seat|counsel+ing|spot round|wait[- ]?list|merit list|allot|"
    r"supernumerary|\bNRI\b|\bCLAT\b|\bAILET\b|last date|refund|withdraw", re.I)
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}


def fetch(url):
    last_err = None
    for attempt in range(2):
        for ctx in (None, ssl._create_unverified_context()):
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=40, context=ctx) as r:
                    return r.read().decode("utf-8", "replace")
            except urllib.error.URLError as e:
                last_err = e
                if not isinstance(e.reason, ssl.SSLError):
                    break
            except Exception as e:
                last_err = e
                break
        if attempt == 0:
            time.sleep(2)
    raise last_err or RuntimeError("Fetch failed")


class Links(HTMLParser):
    """Collects {absolute http(s) url: link text} from a page."""
    def __init__(self, base):
        super().__init__()
        self.base, self.out, self.href, self.text = base, {}, None, []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        h = (dict(attrs).get("href") or "").strip()
        u = urllib.parse.urldefrag(urllib.parse.urljoin(self.base, h))[0] if h else ""
        self.href = u if urllib.parse.urlparse(u).scheme in ("http", "https") else None
        self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.out.setdefault(self.href, " ".join(" ".join(self.text).split()))
            self.href = None


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def notify(items):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat and items):
        return
    for i in range(0, len(items), 8):
        text = "\n\n".join(f"{x['nlu']}\n{x['title']}\n{x['url']}" for x in items[i:i + 8])
        body = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000],
                                       "disable_web_page_preview": "true"}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", body, timeout=20)
        except Exception as e:
            print("Telegram failed:", e, file=sys.stderr)


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>NLU Radar</title>
<style>
:root{--bg:#f7f8f6;--fg:#17201b;--mut:#5d6a62;--ln:#d9dfd9;--acc:#0a6a4b;--tint:#e4f2ec}
@media(prefers-color-scheme:dark){:root{--bg:#101614;--fg:#e4ebe6;--mut:#92a097;--ln:#26312b;--acc:#62d4a4;--tint:#16282a}}
*{box-sizing:border-box}
body{margin:0 auto;max-width:42rem;padding:1.25rem 1rem 3rem;background:var(--bg);color:var(--fg);font:1rem/1.5 system-ui,sans-serif}
h1{font-size:1.5rem;margin:0 0 .25rem}
p,label,summary{color:var(--mut)}
ul{list-style:none;padding:0;margin:1rem 0}
li{padding:.75rem 0 .75rem .75rem;border-bottom:1px solid var(--ln)}
li.hot{border-left:3px solid var(--acc);background:var(--tint)}
a{color:var(--fg);overflow-wrap:anywhere}
small{display:flex;justify-content:space-between;gap:1rem;color:var(--mut)}
</style>
<h1>NLU Radar</h1>
<p>New notices from every NLU website, newest first.</p>
<label><input type="checkbox" id="hot" checked> Only admission, seat and counselling notices</label>
<ul id="list"></ul>
<details><summary id="sum"></summary><ul id="sites"></ul></details>
<script>
const D=__DATA__,$=i=>document.getElementById(i);
const e=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const when=t=>new Date(t).toLocaleString("en-IN",{timeZone:"Asia/Kolkata",day:"numeric",month:"short",hour:"numeric",minute:"2-digit"});
function draw(){
 const rows=D.feed.filter(x=>!$("hot").checked||x.hot);
 $("list").innerHTML=rows.length?rows.map(x=>`<li class="${x.hot?"hot":""}"><a href="${e(x.url)}" rel="noopener">${e(x.title)}</a><small><span>${e(x.nlu)}</span><time>${when(x.t)}</time></small></li>`).join(""):"<li>Nothing new yet. The first run only records what each site already shows.</li>";
}
const up=D.sites.filter(s=>s.ok).length;
$("sum").textContent=`${up} of ${D.sites.length} sites reachable`;
$("sites").innerHTML=D.sites.map(s=>`<li><a href="${e(s.url)}" rel="noopener">${e(s.name)}</a><small><span>${s.ok===false?e(s.err||"failed"):s.ok?"working":"not checked yet"}</span></small></li>`).join("");
$("hot").onchange=draw;draw();
</script>
"""


def write_page(feed, state):
    sites = [{"name": n, "url": u, **state["status"].get(n, {"ok": None})} for n, u in SOURCES]
    data = json.dumps({"feed": feed, "sites": sites}).replace("</", "<\\/")
    os.makedirs("site", exist_ok=True)
    with open("site/index.html", "w", encoding="utf-8") as f:
        f.write(PAGE.replace("__DATA__", data))


def grab(src):
    name, url = src
    try:
        parser = Links(url)
        parser.feed(fetch(url))
        if not parser.out:
            raise RuntimeError("no links found; page may need JavaScript")
        return name, parser.out, ""
    except Exception as e:
        return name, None, (str(e)[:90] or type(e).__name__)


def main():
    state = load("state.json", {"seen": {}, "status": {}})
    feed = load("feed.json", [])
    before = json.dumps([state, feed], sort_keys=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fresh = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(grab, SOURCES))
    for name, links, err in results:
        if links is None:
            state["status"][name] = {"ok": False, "err": err}
            print("FAILED", name, err, file=sys.stderr)
            continue
        state["status"][name] = {"ok": True}
        old = state["seen"].get(name)
        seen = None if old is None else set(old)  # first visit only records a baseline
        if seen is not None:
            for href, title in links.items():
                if href in seen:
                    continue
                title = title or urllib.parse.unquote(href.rsplit("/", 1)[-1]) or href
                hot = name in ALWAYS_HOT or bool(HOT.search(title + " " + urllib.parse.unquote(href)))
                fresh.append({"t": now, "nlu": name, "title": title[:200], "url": href, "hot": hot})
        state["seen"][name] = sorted((seen or set()) | set(links))
    feed = (fresh + feed)[:300]
    if json.dumps([state, feed], sort_keys=True) == before:
        return  # nothing changed, so no commit
    save("state.json", state)
    save("feed.json", feed)
    write_page(feed, state)
    notify([x for x in fresh if x["hot"]])

if __name__ == "__main__":
    main()
