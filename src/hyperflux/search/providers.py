"""Fetch search results from several engines at once and merge them.

Bing (RSS), DuckDuckGo (HTML) and the ddgs library run in parallel. Their lists are merged by
reciprocal rank fusion: a page that several engines rank high comes first, and one engine
being slow or empty no longer holds up the search (ddgs often takes 5 s and returns nothing).
"""

import threading
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import requests

from hyperflux.search.text import clean_search_text, normalize_result_url

try:
    from ddgs import DDGS
except ImportError:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        DDGS = None


class _DuckDuckGoHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results = []
        self._field = None
        self._text = []
        self._href = ""

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        classes = (dict(attrs).get("class") or "").split()
        if "result__a" in classes:
            self._field = "title"
            self._text = []
            self._href = dict(attrs).get("href") or ""
        elif "result__snippet" in classes:
            self._field = "body"
            self._text = []

    def handle_data(self, data):
        if self._field:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._field:
            text = " ".join("".join(self._text).split())
            if text:
                if self._field == "title":
                    self.results.append({
                        "title": text,
                        "body": "",
                        "url": self._href,
                    })
                elif self.results and not self.results[-1]["body"]:
                    self.results[-1]["body"] = text
            self._field = None
            self._text = []


def _search_ddgs(query, max_results):
    if DDGS is None:
        return []
    try:
        with DDGS() as ddgs:
            return list(ddgs.text(query, max_results=max_results))
    except Exception:
        return []


def _search_bing_rss(query, max_results):
    response = requests.get(
        "https://www.bing.com/search",
        params={
            "q": query,
            "format": "rss",
            "setlang": "en-US",
            "cc": "us",
        },
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=15,
    )
    response.raise_for_status()
    root = ET.fromstring(response.content)
    results = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        body = (item.findtext("description") or "").strip()
        url = (item.findtext("link") or "").strip()
        if title or body:
            results.append({"title": title, "body": body, "url": url})
        if len(results) >= max_results:
            break
    return results


def _search_duckduckgo_html(query):
    response = requests.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=15,
    )
    response.raise_for_status()
    parser = _DuckDuckGoHTMLParser()
    parser.feed(response.text)
    return parser.results


ENGINE_WAIT = 1.5  # seconds to wait for a second engine once one has answered
ENGINE_TIMEOUT = 8.0  # seconds before giving up on all of them
_FUSION_K = 60  # the usual constant for reciprocal rank fusion


def _engines():
    return [("bing", _search_bing_rss), ("duckduckgo", lambda query, count: _search_duckduckgo_html(query)),
            ("ddgs", _search_ddgs)]


def _normalize(result):
    if not isinstance(result, dict):
        return None
    title = clean_search_text(str(result.get("title") or ""))
    body = clean_search_text(str(result.get("body") or ""))
    url = normalize_result_url(str(result.get("url") or result.get("href") or result.get("link") or ""))
    if not (title or body):
        return None
    return {"title": title or "Untitled result", "body": body, "url": url}


def _url_key(url, title):
    key = (url or title or "").casefold().split("#")[0]
    for prefix in ("https://", "http://", "www."):
        key = key[len(prefix):] if key.startswith(prefix) else key
    return key.rstrip("/")


def fuse(lists, max_results):
    """Merge ranked result lists: each result scores 1/(K + rank) in every list it is in; the
    longest snippet is kept. Results several engines agree on rise to the top."""
    scores, merged, order, by_title = {}, {}, [], {}
    for results in lists:
        for rank, result in enumerate(results):
            key = _url_key(result.get("url"), result.get("title"))
            if not key:
                continue
            # The same page in another language or path ("Genshin Impact – Step Into a Vast
            # Magical World" three times) counts once.
            title = " ".join(str(result.get("title") or "").casefold().split())
            if len(title) > 25:
                key = by_title.setdefault(title, key)
            if key not in merged:
                merged[key] = dict(result)
                order.append(key)
            elif len(result.get("body") or "") > len(merged[key].get("body") or ""):
                merged[key]["body"] = result["body"]
            scores[key] = scores.get(key, 0.0) + 1.0 / (_FUSION_K + rank + 1)
    order.sort(key=lambda key: -scores[key])  # stable: ties keep the first engine's order
    return [merged[key] for key in order[:max_results]]


def fetch_search_results(query: str, max_results=3, engines=None, wait=ENGINE_WAIT, timeout=ENGINE_TIMEOUT):
    """Return up to max_results {title, body, url} dicts; raise RuntimeError if every engine fails."""
    query = query.strip()
    max_results = max(1, min(int(max_results), 8))
    if not query:
        return []
    engines = engines or _engines()
    found, errors, lock = {}, [], threading.Lock()
    done = threading.Event()

    def run(name, search):
        try:
            results = [r for r in (_normalize(x) for x in (search(query, max_results) or [])) if r]
        except (requests.exceptions.RequestException, ET.ParseError, ValueError) as error:
            results = []
            with lock:
                errors.append(f"{name} search unavailable: {error}")
        except Exception as error:  # an engine's own bug must not break the search
            results = []
            with lock:
                errors.append(f"{name} search failed: {error}")
        with lock:
            found[name] = results
            if len(found) == len(engines):
                done.set()

    for name, search in engines:
        threading.Thread(target=run, args=(name, search), daemon=True).start()
    started = time.monotonic()
    first_answer = None
    while not done.is_set():
        now = time.monotonic()
        with lock:
            answered = sum(1 for results in found.values() if results)
        if answered >= 2:
            break  # two engines agree on enough; the slow one is not waited for
        if answered and first_answer is None:
            first_answer = now
        if now - started >= timeout or (first_answer is not None and now - first_answer >= wait):
            break
        done.wait(0.05)
    with lock:
        lists = [found[name] for name, _ in engines if found.get(name)]
        problems = list(errors)
    if not lists:
        if problems:
            raise RuntimeError(problems[0])
        return []
    return fuse(lists, max_results)
