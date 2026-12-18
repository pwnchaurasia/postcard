"""View counts for `postcard stats`, read from a small nginx log on your server.

nginx writes one line per page request to <remote_root>/logs/views.log (format `postcard_views`, set up by
`postcard server nginx`). Nothing is added to the pages: no cookies, no scripts, no third parties.

Counted: GET requests for a page that returned 200/304. Not counted:
  - the offline worker saving pages in the background (it sends `X-Postcard-Precache: 1`)
  - link previews and crawlers (WhatsApp, Slack, iMessage, bots…): shown separately as "previews"
  - images, CSS and the index page
"People" are distinct (IP address, browser) pairs: a rough count, not an identity.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

LOG_FORMAT = ("log_format postcard_views "
              "'$time_iso8601\\t$request_method\\t$status\\t$request_uri\\t$remote_addr\\t$http_x_postcard_precache\\t$http_user_agent';")
PAGE_URI = re.compile(r"^/([A-Za-z0-9]{12})(?:/([^/]*))?/?$")
# Link unfurlers and robots: counted as previews, never as people.
PREVIEWER = re.compile(
    r"bot|crawl|spider|slurp|preview|facebookexternalhit|whatsapp|telegram|slack|discord|skype|embedly|"
    r"pinterest|vkshare|quora|curl|wget|python-|go-http|okhttp|headless|lighthouse|monitor",
    re.I,
)


@dataclass
class PageStats:
    views: int = 0
    previews: int = 0
    last: datetime | None = None
    people: set[tuple[str, str]] = field(default_factory=set)
    sub_views: dict[str, int] = field(default_factory=dict)  # folder sub-page slug -> views

    @property
    def visitors(self) -> int:
        return len(self.people)


def parse(log: str, since: datetime | None = None) -> dict[str, PageStats]:
    """page id -> stats. Unknown or malformed lines are skipped."""
    out: dict[str, PageStats] = {}
    for line in log.splitlines():
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        when_s, method, status, uri, ip, precache, agent = parts[:7]
        if method != "GET" or status not in ("200", "304") or precache == "1":
            continue
        m = PAGE_URI.match(uri.split("?", 1)[0])  # $request_uri: what the reader asked for, query included
        if not m:
            continue
        try:
            when = datetime.fromisoformat(when_s).astimezone().replace(tzinfo=None)
        except ValueError:
            continue
        if since and when < since:
            continue
        st = out.setdefault(m.group(1), PageStats())
        if PREVIEWER.search(agent):
            st.previews += 1
            continue
        st.views += 1
        st.people.add((ip, agent))
        st.last = max(st.last, when) if st.last else when
        slug = m.group(2) or ""
        st.sub_views[slug] = st.sub_views.get(slug, 0) + 1
    return out
