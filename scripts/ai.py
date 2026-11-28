"""Writes Nepali news as proper English news stories.

Main writer: Google Gemini (free tier, key in GEMINI_KEY).
Backup: GitHub's own AI models (no key needed, uses the workflow's GITHUB_TOKEN).
Each model's daily allowance is tracked; when one is used up the next one takes over.
Every story is checked before it is accepted: all numbers in the English story must exist in
the original article, and the story must not be cut short.
"""
import json
import os
import re
import time

import requests

BATCH = 5                      # stories per AI request (saves the daily request allowance)
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
GH_MODELS = "https://models.github.ai/inference/chat/completions"
GH_LIST = []                   # GitHub Models was shut down on 30 July 2026 – no free backup left
CATS = ["Politics", "Share Market", "Gold & Silver", "Fuel & Oil", "Tax & Customs", "Banking & Finance", "Business", "Trade & Transport", "Textile & Fabric", "Automobile", "Auto · India & World", "Economy", "Kathmandu", "Provinces", "Crime", "Weather & Disasters", "Society", "Health", "Education", "Sports", "Entertainment", "Technology", "Tourism", "Agriculture", "Energy", "Infrastructure", "Diaspora", "World & Nepal"]

# Categories where rule changes and trader notes matter (business, money and goods)
BUSINESS = {"Tax & Customs", "Trade & Transport", "Textile & Fabric", "Business", "Banking & Finance", "Economy",
            "Fuel & Oil", "Share Market", "Gold & Silver"}

# trader notes: not for share-market or gold stories (other apps cover those) – never market tips
NOTE_CATS = BUSINESS - {"Share Market", "Gold & Silver"}

TAGS = ["none", "goods delayed", "road closed", "strike", "india side", "power cut", "water cut", "traffic", "auction", "tender"]

SYSTEM = """You are a senior editor at an English-language newspaper in Kathmandu.
You receive news articles from Nepali news sites, usually written in Nepali.
For each article, write the story again as a natural, fluent English news report, the way
The Kathmandu Post or Reuters would write it. Do NOT translate word for word: explain the news
clearly so an English reader fully understands what happened, who is involved, why it matters
and what happens next.

Strict rules:
- Keep EVERY fact from the article. Never add facts, guesses, opinions or background that is not in the article.
- Copy every number exactly as in the article (amounts, counts, ages, percentages, dates). Never add a
  number, year or date that is not in the article (no AD year for a BS date, no calculated totals). Write numbers
  with Western digits (convert Devanagari digits). Keep Nepali money units exactly as written, never
  convert them: "Rs 5 lakh", "Rs 5 crore", "Rs 8.89 arba", "Rs 30 kharba", "3 ropani". (For reference only:
  1 arba = 1 billion, 1 kharba = 100 billion. Do NOT write million/billion/trillion for a Nepali amount.)
  Do not convert Bikram Sambat (BS) dates to AD.
- Spell Nepali names and places the standard English way (e.g. Pushpa Kamal Dahal, Lalitpur, Koshi Province).
- When a Nepali term would confuse an English reader, explain it in a few words the first time
  (e.g. "ward chair (head of the local ward)").
- "body" is the complete story as paragraphs: as long and complete as the original, nothing left out,
  never a shortened version. If the article is already in English, keep all of its content and
  wording, only tidying obvious errors.
- "points" are 3 to 5 short key points. "summary" is 2 to 4 sentences.
- "headline" is a clear English news headline (no clickbait, no quotes unless the article is about a quote).
- "category": one of {cats}. Choose the most specific:
  "Share Market" = NEPSE, shares, IPOs, brokers, SEBON, mutual funds;
  "Gold & Silver" = gold/silver prices, FENEGOSIDA, bullion, jewellery trade;
  "Fuel & Oil" = petrol, diesel, LPG, kerosene, Nepal Oil Corporation, fuel prices and supply;
  "Automobile" = cars, bikes, scooters, EVs, trucks and buses in Nepal: launches, prices, dealers, imports, sales;
  "Auto · India & World" = car/bike/EV launches and auto industry news from India or other countries;
  "Tax & Customs" = customs duty, tariffs, VAT, excise, income tax, import/export rules, quotas, customs valuation;
  "Banking & Finance" = banks, Nepal Rastra Bank, interest rates, loans, cooperatives, insurance;
  "Economy" = budget, inflation, trade deficit, remittance totals, GDP, revenue, foreign exchange;
  "Trade & Transport" = movement of goods: customs points and dry ports (Birgunj, Bhairahawa, Biratnagar…), border
  crossings, trucks and freight, highway closures that hold up goods, transport or carrier strikes, bandhs
  that stop goods, India-side border/export rules that affect goods coming to Nepal (NOT India's GST);
  "Textile & Fabric" = fabric, sarees, garments, yarn, cotton, weaving, textile industry and the textile
  trade in Nepal, and supplier markets in India (Surat, Ahmedabad, Bhilwara, Ludhiana, Erode…);
  "Business" = companies, industry, markets and prices not covered above;
  "Kathmandu" = Kathmandu Valley local news; "Provinces" = local news outside the valley;
  "Crime" = arrests, police cases, court cases about crimes, corruption arrests;
  "Weather & Disasters" = weather, floods, landslides, earthquakes, fires;
  "Energy" = electricity, hydropower, NEA; "Infrastructure" = roads, bridges, airports, big projects;
  "Diaspora" = Nepalis abroad; "World & Nepal" = foreign news that directly involves Nepal.
- Articles marked scope="world" are automobile news from India or abroad: always set nepal_related true and
  category "Auto · India & World".
- "nepal_related": true only if the story is about Nepal, happens in Nepal, or directly involves Nepal or
  Nepalis (including the Nepal market, Nepali companies, Nepalis abroad). Foreign news with no Nepal link
  (e.g. a crypto exchange hack abroad, another country's elections) is false.
- "rule_change": true ONLY if the story reports an actual new or changed rule, rate or price that affects
  businesses or traders: customs duty, tariffs, VAT, excise, income tax, import/export rules or bans, quotas,
  customs valuation, Nepal Rastra Bank directives, policy or interest rates, fuel price changes, and any rule
  about textiles or garments. Plain market reports, opinions, speeches, plans, strategies, appointments, roads or services opening or
  closing, and proposals not yet decided are false.
- "major": true ONLY for rare, nationally important breaking news that most people in Nepal would want
  to know immediately: a disaster or accident with several deaths, a new prime minister or government
  falling, a nationwide shutdown or curfew, a big earthquake. Routine arrests, statements, protests,
  meetings and price changes are false. On a normal day at most 2-3 stories are major.
- "tag": one label when it clearly fits, else "none": "goods delayed" (goods held at customs/ports/borders),
  "road closed" (a road or highway blocked or closed), "strike" (a strike or bandh called or happening),
  "india side" (a rule or event on the Indian side that affects goods coming to Nepal), "power cut" (planned
  or ongoing electricity cut), "water cut" (drinking-water supply stopped), "traffic" (traffic diversion or
  route change), "auction" (a government, bank, police or customs auction of goods, vehicles or property),
  "tender" (a government tender to buy fabric, cloth, uniforms or textile goods). Otherwise "none".
- "auction_type": only when tag is "auction": "vehicles", "fabric & clothes", "goods", "property" or "other"; else "none".
- "trader_note": "" unless the article reports something that DIRECTLY changes costs, prices, duties or taxes,
  supply of goods, demand, bank credit or interest, payments, or the movement of goods for traders and importers
  in Nepal. Then ONE short sentence on that effect, based strictly on the article (no new facts, numbers or
  guesses, no advice to buy or sell). Staff appointments, promotions, awards, trainings, company events,
  profits of one company, politics, crime, visas and anything else: "".
- "effective_bs": only when the article states the exact date a new rule, rate or price starts: that date as
  BS "YYYY-MM-DD" with Western digits, copied from the article; otherwise "".
- "keys": 3 to 6 short English names that identify what the story is about (organisations, people, places,
  goods, laws), e.g. ["Department of Customs", "fabric", "Birgunj"]. Use the same spelling every time.
Return JSON only.""".replace("{cats}", ", ".join(CATS))

SCHEMA = {
    "type": "OBJECT",
    "properties": {"stories": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "STRING"},
            "nepal_related": {"type": "BOOLEAN"},
            "category": {"type": "STRING", "enum": CATS},
            "headline": {"type": "STRING"},
            "points": {"type": "ARRAY", "items": {"type": "STRING"}},
            "summary": {"type": "STRING"},
            "body": {"type": "ARRAY", "items": {"type": "STRING"}},
            "major": {"type": "BOOLEAN"},
            "rule_change": {"type": "BOOLEAN"},
            "tag": {"type": "STRING", "enum": TAGS},
            "auction_type": {"type": "STRING", "enum": ["none", "vehicles", "fabric & clothes", "goods", "property", "other"]},
            "trader_note": {"type": "STRING"},
            "effective_bs": {"type": "STRING"},
            "keys": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["id", "nepal_related", "category", "headline", "points", "summary", "body", "major", "rule_change",
                     "tag", "auction_type", "trader_note", "effective_bs", "keys"],
    }}},
    "required": ["stories"],
}

DEV = str.maketrans("०१२३४५६७८९", "0123456789")


WORDS = {"दश": 10, "दस": 10, "एघार": 11, "बाह्र": 12, "तेह्र": 13, "चौध": 14, "पन्ध्र": 15, "सोह्र": 16,
         "सत्र": 17, "अठार": 18, "उन्नाइस": 19, "बीस": 20, "बिस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40,
         "पचास": 50, "साठी": 60, "सत्तरी": 70, "असी": 80, "नब्बे": 90, "सय": 100}
MULT = {"हजार": 1_000, "लाख": 100_000, "करोड": 10_000_000, "अर्ब": 1_000_000_000,
        "thousand": 1_000, "lakh": 100_000, "crore": 10_000_000, "million": 1_000_000, "billion": 1_000_000_000}


UNITS = {"हजार": 1e3, "लाख": 1e5, "करोड": 1e7, "अर्ब": 1e9, "खर्ब": 1e11,
         "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7, "arba": 1e9, "arab": 1e9,
         "kharba": 1e11, "kharab": 1e11, "million": 1e6, "billion": 1e9, "trillion": 1e12}
AMT = re.compile(r"(\d+(?:\.\d+)?)\s*(हजार|लाख|करोड|अर्ब|खर्ब|thousand|lakhs?|crores?|arba|arab|kharba|kharab|"
                 r"million|billion|trillion)(?![a-z])", re.I)


# Nepali numbers written with words and units: "१४ हजार १३८" = 14138, "तीन हजार" = 3000,
# "१ लाख ३३ हजार ३३४" = 133334, "चार सय" = 400, "२०.७ मिलियन" = 20,700,000
SMALL = {"एक": 1, "दुई": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छ": 6, "सात": 7, "आठ": 8, "नौ": 9,
         "डेढ": 1.5, "अढाई": 2.5, "साढे दुई": 2.5}
NE_UNITS = {"सय": 1e2, "हजार": 1e3, "लाख": 1e5, "करोड": 1e7, "अर्ब": 1e9, "खर्ब": 1e11,
            "मिलियन": 1e6, "बिलियन": 1e9, "ट्रिलियन": 1e12}
_UNIT_RX = "|".join(NE_UNITS)
_CHAIN = re.compile(r"((?:\d+(?:\.\d+)?\s*(?:" + _UNIT_RX + r")\s*)+)(\d+(?:\.\d+)?)?")


def nepali_values(text):
    """Every value written as a Nepali chain of numbers and units (each running total counts)."""
    t = re.sub(r"(?<=\d),(?=\d)", "", (text or "").translate(DEV))
    for w, v in sorted({**WORDS, **SMALL}.items(), key=lambda x: -len(x[0])):
        t = re.sub(r"(?<![\u0900-\u097F])" + w + r"(?=\s*(?:" + _UNIT_RX + r"))", str(v), t)
    vals = set()
    for m in _CHAIN.finditer(t):
        total = 0.0
        for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*(" + _UNIT_RX + ")", m.group(1)):
            total += float(n) * NE_UNITS[u]
            vals.add(total)
        if m.group(2):
            vals.add(total + float(m.group(2)))
    return vals


def amounts_with_text(text):
    t = re.sub(r"(?<=\d),(?=\d)", "", (text or "").translate(DEV))
    return [(float(m.group(1)) * UNITS[m.group(2).lower()], m.group(0)) for m in AMT.finditer(t)]


def amounts(text):
    """All money/size amounts in the article as plain values, including combinations such as
    '८ अर्ब ८९ करोड' (8.89 arba)."""
    t = re.sub(r"(?<=\d),(?=\d)", "", (text or "").translate(DEV))
    # Nepali fractions: साढे 5 = 5.5, सवा 5 = 5.25, पौने 5 = 4.75, डेढ = 1.5, अढाई = 2.5
    t = re.sub(r"साढे\s*(\d+)", lambda m: str(int(m.group(1)) + 0.5), t)
    t = re.sub(r"सवा\s*(\d+)", lambda m: str(int(m.group(1)) + 0.25), t)
    t = re.sub(r"पौने\s*(\d+)", lambda m: str(int(m.group(1)) - 0.25), t)
    t = re.sub(r"डेढ\s*(?=हजार|लाख|करोड|अर्ब|खर्ब)", "1.5 ", t)
    t = re.sub(r"अढाई\s*(?=हजार|लाख|करोड|अर्ब|खर्ब)", "2.5 ", t)
    vals = [v for v, _ in amounts_with_text(t)]
    # chains such as '२ करोड ७९ लाख ९९ हजार' or '८ अर्ब ८९ करोड' (every running total counts)
    for m in re.finditer(r"(?:\d+(?:\.\d+)?\s*(?:खर्ब|अर्ब|करोड|लाख|हजार)\s*){2,}", t):
        total = 0.0
        for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*(खर्ब|अर्ब|करोड|लाख|हजार)", m.group(0)):
            total += float(n) * UNITS[u]
            vals.append(total)
    for m in re.finditer(r"(?<![\d.])(\d{4,}(?:\.\d+)?)(?![\d.])", t):   # plain big numbers, e.g. Rs 3000000000
        vals.append(float(m.group(1)))
    return vals


def _fmt(x):
    return str(int(x)) if float(x).is_integer() else str(round(x, 2))


def numbers(text, source=False):
    t = (text or "").translate(DEV)
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    found = set(re.findall(r"\d{2,}(?:\.\d+)?", t))
    if source:  # numbers an English writer may correctly write differently ("50 हजार" -> 50,000)
        for w, v in WORDS.items():
            if w in t:
                found.add(str(v))
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(हजार|लाख|करोड|अर्ब|thousand|lakh|crore|million|billion)", t):
            n = float(m.group(1))
            v = n * MULT[m.group(2)]
            found.add(_fmt(v))
            if m.group(2) == "लाख" or m.group(2) == "lakh":
                found.add(_fmt(v / 1_000_000))          # 15 lakh = 1.5 million
            if m.group(2) in ("करोड", "crore"):
                found.add(_fmt(v / 1_000_000))          # 5 crore = 50 million
            if m.group(2) in ("अर्ब",):
                found.add(_fmt(v / 1_000_000_000))
        for a in re.findall(r"\d+", t):                    # parts of decimals ("2,690.15" -> 2690, 15)
            found.add(a)
    return found


JUNK = re.compile(r"newsletter|sign up|subscribe|follow us|read more|also read|advertisement|©|all rights reserved", re.I)


def is_english(text):
    t = (text or "")[:2000]
    return len(t) > 200 and sum(c.isascii() for c in t) > 0.9 * len(t)


def english_body(text):
    """The original English article as clean paragraphs."""
    paras = [p.strip() for p in re.split(r"\n+", text or "") if p.strip()]
    return [p for p in paras if len(p) > 40 and not JUNK.search(p)]


def check(src, res):
    """Returns None if the English story is acceptable, otherwise the reason."""
    if not res.get("headline") or not isinstance(res.get("body"), list) or not res["body"]:
        return "empty"
    if not res.get("nepal_related", True):
        return None
    body = "\n".join(res["body"])
    if is_english(src["text"]):          # the original English article is used as the full story
        body = src["text"]
    if len(src["text"]) >= 1500 and len(body) < 600:
        return "too short"
    if len(body) < 120:
        return "too short"
    src_len = min(len(src["text"]), 12000)
    need = 0.45 if src_len <= 6000 else 0.33      # very long pages often include unrelated extra text
    if src_len > 600 and len(body) < need * src_len:
        return f"shortened ({len(body)} of {src_len} characters)"
    have = numbers(src["text"] + " " + src["title"], source=True)
    nv = nepali_values(src["text"] + " " + src["title"])
    have |= {_fmt(v) for v in nv} | {_fmt(v / 1e6) for v in nv} | {_fmt(v / 1e9) for v in nv}
    eng = body + " " + res["headline"] + " " + res.get("summary", "") + " " + " ".join(res.get("points", [])) + \
        " " + res.get("trader_note", "")
    # money amounts ("Rs 28 million", "8.89 arba") are checked by value further down, not digit by digit
    out = numbers(AMT.sub(" ", re.sub(r"(?<=\d),(?=\d)", "", eng.translate(DEV))))
    invented = sorted(n for n in out - have if n not in {"00"})
    if invented:
        return "numbers not in the article: " + ", ".join(invented[:5])
    src_vals = amounts(src["text"] + " " + src["title"]) + list(nv)
    for v, txt in amounts_with_text(body + " " + res["headline"] + " " + res.get("summary", "") + " " +
                                    " ".join(res.get("points", [])) + " " + res.get("trader_note", "")):
        if not any(abs(v - x) <= 0.006 * x for x in src_vals):
            return f"amount not in the article: {txt}"
    return None


def prompt(batch, limit=12000):
    parts = []
    for b in batch:
        scope = ' scope="world"' if b.get("scope") == "world" else ""
        parts.append(f'<article id="{b["id"]}" source="{b["source"]}"{scope}>\nTITLE: {b["title"]}\n\n{b["text"][:limit]}\n</article>')
    return ("Rewrite each article below as instructed. Return {\"stories\": [...]} with one entry per article, "
            "using the same id.\n\n" + "\n\n".join(parts))


class Writer:
    def __init__(self, state, start=0):
        today = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 8 * 3600))   # Google resets at Pacific midnight
        if state.get("day") != today:
            state = {"day": today, "used": {}, "blocked": {}, "models": state.get("models")}
        self.state = state
        self.key = os.environ.get("GEMINI_KEY", "")
        self.gh = os.environ.get("GITHUB_TOKEN", "")
        self.slow = {}
        self.deadline = time.time() + int(os.environ.get("RUN_SECONDS", "420")) + 60
        self.rejects = []
        self.log = {"requests": 0, "stories": 0, "rejected": [], "errors": []}
        if not state.get("models") or state.get("models_checked", 0) < time.time() - 86400 or state.get("order_v") != 2:
            state["order_v"] = 2
            state["models"] = self.pick_gemini_models()
            state["models_checked"] = int(time.time())
        g = state["models"]
        k = start % max(1, min(3, len(g)))          # each parallel writer starts on a different model
        g = g[k:k + 1] + g[:k] + g[k + 1:]
        self.chain = [("gemini", m) for m in g] + [("github", m) for m in GH_LIST]

    # ---- which Gemini models this key can use (newest Flash first)
    def pick_gemini_models(self):
        if not self.key:
            return []
        try:
            r = requests.get(f"{GEMINI}/models?pageSize=200", headers={"x-goog-api-key": self.key}, timeout=20)
            r.raise_for_status()
            names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
        except Exception as ex:
            self.log["errors"].append(f"model list: {ex}"[:200])
            return ["gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]

        def ver(n):
            m = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
            return float(m.group(1)) if m else 0

        bad = re.compile(r"image|tts|live|audio|embed|thinking|exp|8b|robotics|computer|native")
        flash = sorted([n for n in names if re.fullmatch(r"gemini-\d+(\.\d+)?-flash", n)], key=ver, reverse=True)
        lite = sorted([n for n in names if re.fullmatch(r"gemini-\d+(\.\d+)?-flash-lite", n)], key=ver, reverse=True)
        # Flash-Lite answers quickly and writes these stories well; full Flash is the fallback.
        lite_prev = sorted([n for n in names if "flash-lite" in n and "preview" in n and not bad.search(n)],
                           key=ver, reverse=True)
        order = []
        for n in lite_prev[:1] + (["gemini-flash-lite-latest"] if "gemini-flash-lite-latest" in names else []) + \
                 lite[:1] + (["gemini-flash-latest"] if "gemini-flash-latest" in names else []) + flash[:1]:
            if n not in order:
                order.append(n)
        return order or ["gemini-2.5-flash", "gemini-2.5-flash-lite"]

    def exhausted(self):
        return all(self.state["blocked"].get(m, 0) > time.time() for _, m in self.chain)

    def _block(self, model, seconds, why):
        self.state["blocked"][model] = int(time.time() + seconds)
        self.log["errors"].append(f"{model}: {why}"[:200])

    # ---- one request
    def _call(self, kind, model, text, system=None, schema=None, parts=None):
        gap = 7 if kind == "gemini" else 4              # stay under the free per-minute limits
        wait = getattr(self, "_last", 0) + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        if kind == "gemini":
            gc = {"temperature": 0.3, "maxOutputTokens": 24000,
                  "responseMimeType": "application/json", "responseSchema": schema or SCHEMA}
            think = self.state.setdefault("think", {}).get(model, "level")
            if think == "level":
                gc["thinkingConfig"] = {"thinkingLevel": "low"}      # Gemini 3: think briefly, answer faster
            elif think == "budget":
                gc["thinkingConfig"] = {"thinkingBudget": 512}       # Gemini 2.5 style
            body = {"systemInstruction": {"parts": [{"text": system or SYSTEM}]},
                    "contents": [{"role": "user", "parts": parts or [{"text": text}]}], "generationConfig": gc}
            try:
                r = requests.post(f"{GEMINI}/models/{model}:generateContent", json=body,
                                  headers={"x-goog-api-key": self.key}, timeout=150)
            except requests.RequestException as ex:
                return 599, f"no answer in time ({type(ex).__name__})", None
            if r.status_code == 400 and "thinking" in r.text.lower() and think != "none":
                self.state["think"][model] = {"level": "budget", "budget": "none"}[think]
                return self._call(kind, model, text, system, schema, parts)
            if r.status_code != 200:
                return r.status_code, r.text[:3000], None
            try:
                j = r.json()
            except Exception:
                return 502, f"unexpected reply ({r.headers.get('content-type')}): " + r.text[:200], None
            cand = (j.get("candidates") or [{}])[0]
            out = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought"))
            return 200, cand.get("finishReason"), out
        body = {"model": model, "temperature": 0.3, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": SYSTEM + "\nJSON shape: " + json.dumps(SCHEMA)},
                             {"role": "user", "content": text}]}
        r, last = None, ""
        for url in (GH_MODELS,):
            try:
                r = requests.post(url, json=body if "github.ai" in url else {**body, "model": model.split("/")[-1]},
                                  timeout=150,
                                  headers={"Authorization": f"Bearer {self.gh}", "Accept": "application/vnd.github+json",
                                           "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
            except requests.RequestException as ex:
                r, last = None, f"{url.split('/')[2]}: {type(ex).__name__}: {str(ex)[:160]}"
                continue
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                break
            last = f"{url.split('/')[2]}: HTTP {r.status_code} {r.headers.get('content-type')} {r.text[:120]}"
        if r is None or not (r.status_code == 200 and "json" in r.headers.get("content-type", "")):
            return 599 if r is None else (r.status_code if r.status_code != 200 else 502), last, None
        if r.status_code != 200:
            return r.status_code, r.text[:400], None
        try:
            return 200, "", r.json()["choices"][0]["message"]["content"]
        except Exception:
            return 502, f"unexpected reply ({r.headers.get('content-type')}): " + r.text[:200], None

    def _failed(self, model, code, info):
        """Handles an unsuccessful answer (pauses the model as needed). True when the answer cannot be used."""
        info = str(info)
        if code == 429:
            daily = re.search(r"PerDay|per day|daily|UserByModelByDay|quota exceeded for metric.*day", info, re.I)
            if daily:
                # Google's free allowance resets at midnight Pacific time (13:45 in Nepal)
                reset = (int(time.time() - 7 * 3600) // 86400 + 1) * 86400 + 7 * 3600
                self._block(model, max(600, reset - time.time()), "daily allowance used up")
                return True
            q = re.search(r'"quotaId":\s*"([^"]+)"', info)
            self.log["errors"].append(f"{model}: 429 {q.group(1) if q else info[:160]}")
            self._block(model, 90, "busy (per-minute limit)")   # free again within a minute or two
            return True
        if code in (400, 403, 404):
            self._block(model, 24 * 3600, f"not usable: HTTP {code} {info[:150]}")
            return True
        if code == 599:
            self.log["errors"].append(f"{model}: {info}")
            self.slow[model] = self.slow.get(model, 0) + 1
            if self.slow[model] >= 2:
                self._block(model, 30 * 60, "too slow right now")
            return True
        if code != 200:
            self._block(model, 120 if code in (500, 502, 503, 504) else 10 * 60, f"HTTP {code} {info[:150]}")
            return True
        return False

    def ask(self, system, schema, parts):
        """One request with a different instruction (used for official notices). Returns the JSON answer or None."""
        for kind, model in self.chain:
            if kind != "gemini" or not self.key or time.time() > self.deadline:
                continue
            if self.state["blocked"].get(model, 0) > time.time():
                continue
            code, info, out = self._call(kind, model, None, system=system, schema=schema, parts=parts)
            self.log["requests"] += 1
            if self._failed(model, code, info):
                continue
            try:
                data = json.loads(out)
            except Exception:
                self.log["errors"].append(f"{model}: reply was not JSON ({info})")
                continue
            self.state["used"][model] = self.state["used"].get(model, 0) + 1
            data["_model"] = model
            return data
        return None

    def write(self, batch):
        """Returns {id: result} for the stories that were written and passed the checks."""
        text = prompt(batch)
        results = {}
        answered = 0
        for kind, model in self.chain:
            if answered >= 2 or time.time() > self.deadline:   # a story that fails twice waits for a later run
                break
            if self.state["blocked"].get(model, 0) > time.time():
                continue
            if kind == "gemini" and not self.key or kind == "github" and not self.gh:
                continue
            if kind == "github":                       # free tier: about 8,000 words of input per request
                out_all, code = {}, 200
                for b in batch:
                    c, info, o = self._call(kind, model, prompt([b], limit=4500))
                    self.log["requests"] += 1
                    if c != 200:
                        code = c
                        break
                    try:
                        out_all.update({s.get("id"): s for s in json.loads(o).get("stories", []) if isinstance(s, dict)})
                    except Exception:
                        pass
                if code != 200 and not out_all:
                    self._block(model, 600 if code != 429 else 1800, f"HTTP {code} {str(info)[:150]}")
                    continue
                out = json.dumps({"stories": list(out_all.values())})
                code = 200
            else:
                code, info, out = self._call(kind, model, text)
                self.log["requests"] += 1
            if self._failed(model, code, info):
                continue
            try:
                data = json.loads(out)
            except Exception:
                self.log["errors"].append(f"{model}: reply was not JSON ({info})")
                continue
            self.state["used"][model] = self.state["used"].get(model, 0) + 1
            answered += 1
            got = {s.get("id"): s for s in data.get("stories", []) if isinstance(s, dict)}
            missing = []
            for b in batch:
                s = got.get(b["id"])
                why = "missing" if s is None else check(b, s)
                if why:
                    self.log["rejected"].append(f"{b['source']} {b['id']} ({model}): {why}")
                    if s is not None and len(self.rejects) < 6:
                        self.rejects.append({"id": b["id"], "model": model, "why": why, "title": b["title"],
                                             "text": b["text"][:8000], "out": s})
                    missing.append(b)
                    continue
                s["_model"] = model
                s["points"] = [p.strip() for p in s.get("points", []) if p.strip()][:5]
                s["body"] = [p.strip() for p in s["body"] if p.strip()]
                results[b["id"]] = s
                self.log["stories"] += 1
            if not missing:
                return results
            batch = missing                             # try the rest with the next model
            text = prompt(batch)
        # stories that no model could write properly are tried again later (at most 3 times)
        for b in batch:
            b["tries"] = b.get("tries", 0) + 1
            if b["tries"] >= 3:
                results[b["id"]] = {"nepal_related": False, "body": None}
        return results

    def report(self):
        return {"used_today": self.state["used"], "models": [m for _, m in self.chain],
                "paused": {m: time.strftime("%H:%M UTC", time.gmtime(t))
                           for m, t in self.state["blocked"].items() if t > time.time()},
                **self.log, "rejected": self.log["rejected"][-15:], "errors": self.log["errors"][-15:]}
