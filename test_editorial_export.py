import os
import unittest
from datetime import timedelta
from unittest.mock import patch

import dashboard
import news_scraper
import requests


class EditorialExportTest(unittest.TestCase):
    def test_authenticated_cached_history_separate_from_feed(self):
        token = "t" * 32
        observed = dashboard.dhaka_now()
        published = observed - timedelta(days=6)
        article = {
            "Publisher": "The Daily Star", "Headline": "A retained test article",
            "Link": "https://www.thedailystar.net/test-123456",
            "PublishedTime": published.isoformat(), "ObservedAt": observed.isoformat(),
            "PublicationTimeSource": "tds-absolute-v1",
        }
        state = {**dashboard.state, "articles": [], "article_cache": {article["Link"]: article},
                 "source_status": {"The Daily Star": {"status": "ready", "observed_at": observed.isoformat()}}}
        client = dashboard.app.test_client()
        path = "/api/internal/editorial/v1/news"
        with patch.dict(os.environ, {"EDITORIAL_NEWS_READ_TOKEN": ""}):
            self.assertEqual(client.get(path).status_code, 503)
        with patch.dict(os.environ, {"EDITORIAL_NEWS_READ_TOKEN": token}), patch.object(dashboard, "state", state):
            self.assertEqual(client.get(path).status_code, 401)
            response = client.get(path, headers={"Authorization": "Bearer " + token})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            record = response.json["articles"][0]
            self.assertEqual(record["source_id"], "daily_star")
            self.assertEqual(record["published_at"], published.isoformat())
            self.assertEqual(record["observed_at"], observed.isoformat())
            self.assertEqual(client.get("/api/news").json["articles"], [])
            self.assertEqual(client.post(path).status_code, 405)


    def test_http_gone_is_an_explicit_tombstone(self):
        moment = dashboard.dhaka_now()
        url = "https://www.thedailystar.net/test-123456"
        response = requests.Response()
        response.status_code = 410
        removed = {}
        with patch.object(news_scraper, "fetch_html", side_effect=requests.HTTPError(response=response)):
            result = news_scraper.extract_daily_star_article(url, "Test", moment, moment - timedelta(hours=1), removed)
        self.assertIsNone(result)
        self.assertIn(url, removed)
