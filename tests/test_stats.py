"""postcard stats: view counts from the nginx log."""

from datetime import datetime
from pathlib import Path

import pytest

from postcard import stats as pstats
from postcard.vault import split_frontmatter

from .test_folders import FOLDER, deployment, run  # noqa: F401  (fixtures)

NOTE = "Travel/Vietnam Micro Blog.md"
SAFARI = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1"
CHROME = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0 Safari/537.36"


def line(uri, *, ip="1.2.3.4", agent=SAFARI, status="200", method="GET", pre="-", when="2026-12-10T09:00:00+05:30"):
    return "\t".join([when, method, status, uri, ip, pre, agent])


def test_parse_counts_only_real_page_views():
    pid = "AbCdEf123456"
    log = "\n".join([
        line(f"/{pid}/note"),
        line(f"/{pid}/note", when="2026-12-11T09:00:00+05:30"),          # same person again
        line(f"/{pid}/?utm=x", ip="5.6.7.8", agent=CHROME, status="304"),  # another person, cached copy
        line(f"/{pid}/note", pre="1"),                                    # offline worker saving it: not a view
        line(f"/{pid}/note", agent="WhatsApp/2.23"),                      # link preview
        line(f"/{pid}/note", agent="Mozilla/5.0 (compatible; Googlebot/2.1)"),
        line(f"/{pid}/note", status="404"),
        line(f"/{pid}/note", method="HEAD"),
        line(f"/{pid}/a/abc.webp"),                                       # an image
        line("/privateIndex"),
        "garbage",
    ])
    st = pstats.parse(log)[pid]
    assert (st.views, st.visitors, st.previews) == (3, 2, 2)
    assert st.last == datetime.fromisoformat("2026-12-11T09:00:00+05:30").astimezone().replace(tzinfo=None)
    assert st.sub_views == {"note": 2, "": 1}
    assert pstats.parse(log, since=datetime(2030, 1, 1)) == {}


def test_stats_command(cfg, deployment, run):
    run("publish", NOTE, "--yes")
    run("publish", FOLDER, "--yes")
    pid = split_frontmatter((cfg.vault / NOTE).read_text())[0]["postcard_id"]
    logs = Path(cfg.remote_root) / "logs"
    assert logs.is_dir()  # created by every publish (ensure_layout), so nginx can write there
    (logs / "views.log").write_text("\n".join([line(f"/{pid}/x"), line(f"/{pid}/x", ip="9.9.9.9")]) + "\n")
    r = run("stats")
    assert r.exit_code == 0, r.output
    assert "Vietnam Micro Blog" in r.output and "Deployment" in r.output
    r = run("stats", NOTE)
    assert "2 views" in r.output and "about 2 people" in r.output


def test_stats_without_log_explains_setup(cfg, run):
    run("publish", NOTE, "--yes")
    with pytest.raises(Exception, match="guide stats"):
        run("stats")


def test_nginx_config_has_the_view_log(cfg, run):
    r = run("server", "nginx")
    assert "log_format postcard_views" in r.output and "logs/views.log postcard_views" in r.output
    assert "$http_x_postcard_precache" in r.output
    assert "$request_uri" in r.output  # not $uri: try_files rewrites that to …/index.html
