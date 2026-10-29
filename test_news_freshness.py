import unittest
from datetime import timedelta
from unittest.mock import patch

from bs4 import BeautifulSoup

import dashboard as dashboard
import news_scraper as scraper
import requests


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


class TbsFailureTests(unittest.TestCase):
    def run_sources(self, detail_error=None, pagination_error=None):
        now = scraper.dhaka_now()
        good = {'Publisher': 'The Business Standard', 'PublishedTime': now.isoformat(),
                'Headline': 'Available story', 'Link': 'https://www.tbsnews.net/good-123456'}
        statuses = {}
        with patch.object(scraper, 'tbs_latest_candidates', return_value=[('https://www.tbsnews.net/deleted-123455', 1), (good['Link'], 1)]), \
             patch.object(scraper, 'extract_tbs_article', side_effect=[detail_error, good] if detail_error else [good, good]), \
             patch.object(scraper, 'tbs_next_page', side_effect=pagination_error, return_value=None):
            articles = scraper.scrape_sources(now - timedelta(hours=5), ['tbs'], source_status=statuses)
        self.assertTrue(any(row['Link'] == good['Link'] for row in articles))
        return statuses['The Business Standard']

    def test_deleted_article_does_not_drop_other_tbs_stories(self):
        for status_code in (404, 410):
            response = requests.Response()
            response.status_code = status_code
            with self.subTest(status_code=status_code):
                status = self.run_sources(requests.HTTPError('Gone', response=response))
                self.assertEqual(status['status'], 'ready')

    def test_timeout_keeps_valid_stories_and_marks_partial(self):
        status = self.run_sources(requests.Timeout('Timed out'))
        self.assertEqual(status['status'], 'partial')

    def test_pagination_failure_keeps_previous_page(self):
        status = self.run_sources(pagination_error=requests.Timeout('Next page unavailable'))
        self.assertEqual(status['status'], 'partial')

    def test_listing_failure_remains_visible_as_error(self):
        statuses = {}
        with patch.object(scraper, 'tbs_latest_candidates', side_effect=requests.Timeout('Listing unavailable')):
            self.assertEqual(scraper.scrape_sources(scraper.dhaka_now(), ['tbs'], source_status=statuses), [])
        self.assertEqual(statuses['The Business Standard']['status'], 'error')


if __name__ == '__main__':
    unittest.main()
