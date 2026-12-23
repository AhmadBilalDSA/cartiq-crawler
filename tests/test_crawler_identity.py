from utils.crawler_identity import DEFAULT_USER_AGENT, crawler_user_agent


def test_default_crawler_user_agent(monkeypatch):
    monkeypatch.delenv("CRAWLER_USER_AGENT", raising=False)
    monkeypatch.delenv("CRAWLER_CONTACT_URL", raising=False)

    assert crawler_user_agent() == DEFAULT_USER_AGENT
    assert crawler_user_agent().startswith("CartIQCrawler/")


def test_configured_crawler_user_agent(monkeypatch):
    monkeypatch.setenv("CRAWLER_USER_AGENT", "CartIQCrawler/9.9 (+https://example.com/bot)")
    monkeypatch.delenv("CRAWLER_CONTACT_URL", raising=False)

    assert crawler_user_agent() == "CartIQCrawler/9.9 (+https://example.com/bot)"


def test_browser_style_user_agent_keeps_crawler_token(monkeypatch):
    monkeypatch.setenv(
        "CRAWLER_USER_AGENT",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    )
    monkeypatch.delenv("CRAWLER_CONTACT_URL", raising=False)

    user_agent = crawler_user_agent()

    assert user_agent.startswith("CartIQCrawler/")
    assert "Chrome/120.0.0.0" in user_agent
