"""The app keys accepted for per-app roles must be real applications.

"reports" sat in these lists for a long time with no applications row behind
it, so no organization could ever enable it. This keeps the hard-coded lists
honest: they must agree with each other, and every key in them must be an
application the seed registers.
"""

from app.models.core_misc import AppRoleAssignment
from app.services import rbac_service
from seeds.seed_applications import APPLICATIONS


def test_app_key_lists_agree():
    assert rbac_service.VALID_APP_KEYS == AppRoleAssignment.VALID_APP_KEYS


def test_every_app_key_is_a_seeded_application():
    seeded = {row[1] for row in APPLICATIONS}
    assert rbac_service.VALID_APP_KEYS <= seeded, rbac_service.VALID_APP_KEYS - seeded


def test_reports_is_not_an_app_key():
    assert "reports" not in rbac_service.VALID_APP_KEYS
    assert not AppRoleAssignment.validate_app_key("reports")
