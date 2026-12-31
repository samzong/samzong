import json
import unittest
from unittest.mock import patch


class PersonalLandOwner(unittest.TestCase):
    def verify(self, repo, owner_login, owner_type, gh_login):
        from queue_github import verify_live_ci
        item = {'repo': repo, 'pr': 1}
        live = {'base': {'repo': {'owner': {'login': owner_login, 'type': owner_type}}}}
        gate = {'authority': 'personal-land', 'full_ci_passed': True}
        with patch('queue_github.gh', return_value=json.dumps({'login': gh_login})), \
                patch('queue_github.live_checks', return_value=[{'bucket': 'pass'}]):
            verify_live_ci(item, live, gate)

    def test_personal_land_uses_the_authenticated_owner(self):
        from queue_github import QueueError
        self.verify('github.com/ada/tool', 'Ada', 'User', 'ada')
        with self.assertRaises(QueueError):
            self.verify('github.com/ada/tool', 'Ada', 'User', 'samzong')
        with self.assertRaises(QueueError):
            self.verify('github.com/ada/tool', 'ada', 'Organization', 'ada')


if __name__ == '__main__':
    unittest.main()
