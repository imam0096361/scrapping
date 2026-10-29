import unittest
from datetime import timedelta
from unittest.mock import patch

from bs4 import BeautifulSoup

import dashboard as dashboard
import news_scraper as scraper


class NewsFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.now = scraper.dhaka_now().replace(microsecond=0)
        self.recent = self.now - timedelta(minutes=20)

    def listing(self, published):
        return ('<div class="card"><h5><a href="/news/test-123456">Story</a></h5>'
                '<div class="card-info"><time datetime="' + published.isoformat()
                + '">3 MIN(s)</time></div></div>')

    def scrape(self, html):
        with patch.object(scraper, 'fetch_html', return_value=html), patch.object(scraper, 'DAILY_STAR_DETAIL_LIMIT', 0):
            return scraper.scrape_daily_star(self.now - timedelta(hours=5))

    def test_old_absolute_date_overrides_fresh_relative_label(self):
        self.assertEqual(self.scrape(self.listing(self.now - timedelta(days=3))), [])

    def test_timestamp_is_stable_across_refreshes(self):
        html = self.listing(self.recent)
        first = self.scrape(html)
        with patch.object(scraper, 'dhaka_now', return_value=self.now + timedelta(minutes=10)):
            second = self.scrape(html)
        self.assertEqual(first[0]['PublishedTime'], second[0]['PublishedTime'])
        self.assertEqual(first[0]['PublishedTime'], self.recent.isoformat())

    def test_does_not_borrow_sibling_timestamp(self):
        html = '<section><div class="card"><h5><a>Old story without date</a></h5></div>' + self.listing(self.recent) + '</section>'
        soup = BeautifulSoup(html, 'html.parser')
        self.assertIsNone(scraper.daily_star_card_published(soup.a))

    def test_date_only_article_preserves_own_listing_time(self):
        html = '<div class="block-article-meta-block">Published : ' + self.recent.strftime('%d %B %Y') + ' Updated : 30 October 2026, 10:00</div>'
        self.assertEqual(scraper.daily_star_article_published(BeautifulSoup(html, 'html.parser'), self.recent), self.recent)

    def test_detail_correction_replaces_listing_record(self):
        record = {'Headline': 'Corrected', 'Link': 'https://www.thedailystar.net/news/test-123456',
                  'Publisher': 'The Daily Star', 'PublishedTime': self.recent.isoformat(),
                  'PublicationTimeSource': 'tds-absolute-v1'}
        with patch.object(scraper, 'fetch_html', return_value=self.listing(self.recent)), patch.object(scraper, 'extract_daily_star_article', return_value=record), patch.object(scraper, 'DAILY_STAR_DETAIL_LIMIT', 1):
            result = scraper.scrape_daily_star(self.now - timedelta(hours=5))
        self.assertEqual(result, [record])

    def test_discards_unverified_tds_cache_and_future_dates(self):
        record = {'Publisher': 'The Daily Star', 'PublishedTime': self.recent.isoformat(), 'Link': 'test'}
        self.assertEqual(dashboard.prune_articles([record]), [])
        self.assertEqual(dashboard.prune_article_cache({'test': record}), {})
        record.update(PublicationTimeSource='tds-absolute-v1', PublishedTime=(self.now + timedelta(days=1)).isoformat())
        self.assertEqual(dashboard.prune_articles([record]), [])

    def test_old_article_date_rejects_misleading_listing_time(self):
        old = self.now - timedelta(days=3)
        html = '<h1>Old story</h1><div class="block-article-meta-block">Published : ' + old.strftime('%d %B %Y') + '</div>'
        with patch.object(scraper, 'fetch_html', return_value=html):
            result = scraper.extract_daily_star_article('test', 'Old story', self.recent, self.now - timedelta(hours=5))
        self.assertIsNone(result)

    def test_expired_baseline_match_requires_review(self):
        recent = {'Publisher': 'Prothom Alo', 'PublishedTime': self.recent.isoformat(), 'Link': 'recent', 'Headline': 'New', 'Category': 'Politics', 'status': 'Covered', 'best_match_link': 'expired', 'best_match_headline': 'Old baseline'}
        comparison = {**dashboard.empty_comparison('ready'), 'coverage_gaps': [recent]}
        with patch.dict(dashboard.state, articles=[recent], comparison=comparison, actions={}):
            result = dashboard.analysis_snapshot(5)
        self.assertEqual(result['comparison_summary']['covered'], 0)
        self.assertEqual(result['comparison_summary']['needs_review'], 1)
        self.assertEqual(result['coverage_gaps'][0]['best_match_link'], '')

    def test_sources_publish_before_later_source_finishes(self):
        record = {'Publisher': 'Prothom Alo', 'PublishedTime': self.recent.isoformat(), 'Link': 'recent'}
        completed = []

        def later_source(*args, **kwargs):
            self.assertEqual(completed, [[record]])
            raise scraper.ScrapeBlockedError('403 test')

        sources = {'first': {'publisher': 'Prothom Alo', 'scraper': lambda *args, **kwargs: [record]},
                   'later': {'publisher': 'Blocked', 'scraper': later_source}}
        statuses = {}
        with patch.dict(scraper.SOURCE_LOOKUP, sources, clear=True):
            result = scraper.scrape_sources(self.now - timedelta(hours=5), ['first', 'later'],
                                            source_status=statuses,
                                            on_source_complete=lambda rows, state: completed.append(rows))
        self.assertEqual(result, [record])
        self.assertEqual(statuses['Blocked']['status'], 'error')

    def test_analysis_recounts_only_active_rows(self):
        recent = {'Publisher': 'Prothom Alo', 'PublishedTime': self.recent.isoformat(), 'Link': 'recent', 'Headline': 'New', 'Category': 'Politics', 'status': 'Potential Gap'}
        old = {**recent, 'Link': 'old', 'PublishedTime': (self.now - timedelta(days=3)).isoformat()}
        comparison = {**dashboard.empty_comparison('ready'), 'coverage_gaps': [recent, old], 'comparison_summary': {'potential_gap': 999}}
        with patch.dict(dashboard.state, articles=[recent], comparison=comparison, actions={}):
            result = dashboard.analysis_snapshot(5)
        self.assertEqual([row['Link'] for row in result['coverage_gaps']], ['recent'])
        self.assertEqual(result['comparison_summary']['potential_gap'], 1)
        self.assertEqual(result['comparison_summary']['competitor_total'], 1)


if __name__ == '__main__':
    unittest.main()
