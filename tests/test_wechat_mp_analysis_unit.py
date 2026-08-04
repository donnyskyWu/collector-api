# tests/test_wechat_mp_analysis_unit.py
from __future__ import annotations

from platforms.wechat_mp.analysis import _diagnose_parse_failure, _extract_article_data


SAMPLE_HTML = """
<html><body><script>
window.wx.cgiData = {
  "articleData": {
    "title": "测试图文",
    "msgid": "2651883347_1",
    "publish_date": "2025-03-15",
    "article_data_new": {
      "read_pv": 42,
      "share_pv": 3,
      "zaikan_cnt": 1,
      "like_cnt": 2,
      "comment_cnt": 0
    }
  }
};
</script></body></html>
"""


def test_extract_article_data_from_wx_cgidata():
    article = _extract_article_data(SAMPLE_HTML)
    assert article.get("article_data_new", {}).get("read_pv") == 42


def test_diagnose_parse_failure_with_login_page():
    msg = _diagnose_parse_failure("<html>请重新登录</html>", "1_1", "2025-01-01")
    assert "登录" in msg


def test_diagnose_parse_failure_with_bad_params():
    msg = _diagnose_parse_failure("<html><body>empty</body></html>", "999_1", "2025-01-01")
    assert "msgid" in msg or "解析" in msg
