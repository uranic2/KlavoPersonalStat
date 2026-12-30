import json
import unittest
from unittest.mock import patch

import retention


def release(number, day, draft=False):
    return dict(id=number, draft=draft, tag_name=f'v1.0.{number}',
                published_at=f'2026-01-{day:02d}T12:00:00Z' if day else None)


class RetentionTests(unittest.TestCase):
    def test_up_to_three_releases_are_kept(self):
        for size in range(4):
            self.assertEqual(retention.expired_releases([[release(i, i) for i in range(1, size+1)]]), [])

    def test_publication_order_across_pages_ignores_drafts_and_duplicates(self):
        pages = [[release(5, 1), release(7, 7, draft=True), release(4, 4), release(6, None)],
                 [release(4, 4), release(3, 5), release(2, 4), release(1, 6)]]
        self.assertEqual([r['id'] for r in retention.expired_releases(pages)], [2, 5])

    def test_apply_deletes_only_expired_release_by_id(self):
        pages = [[release(i, i) for i in range(1, 5)]]
        with patch('retention.subprocess.check_output', return_value=json.dumps(pages)), \
                patch('retention.subprocess.run') as run:
            with patch('sys.argv', ['retention.py']):
                retention.main()
            run.assert_not_called()
            with patch('sys.argv', ['retention.py', '--apply']):
                retention.main()
            run.assert_called_once_with(
                ['gh', 'api', '--method', 'DELETE', 'repos/{owner}/{repo}/releases/1'], check=True)
