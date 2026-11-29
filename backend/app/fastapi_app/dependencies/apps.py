"""
Application gate: refuse an app's routes when the organization has it off.

Permissions say what a *person* may do; whether an *organization* has an app
is a separate question that ``require_permission`` does not ask. Without this
gate, switching an app off hides its navigation while its API keeps
answering, which is not "off".

Usage:
    @router.get("/api/organizations/{org_id}/library/records")
    def endpoint(
        org_id: UUID,
        auth: AuthContext = Depends(require_app_permission("library", Permission.LIBRARY_VIEW)),
    ):
        ...

The organization comes from the ``org_id`` path parameter (falling back to
the active organization), exactly as ``require_permission`` resolves it.
"""

from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.auth import AuthContext, require_permission


def require_app_permission(app_key: str, *required_permissions):
    """
    Dependency factory: ``require_permission(*required_permissions)`` plus a
    check that the organization has ``app_key`` enabled (and that this
    deployment can serve it). Raises 403 ``app_not_enabled`` otherwise.
    Platform admins are not exempt: an app that is off is off for everyone.
    """
    permission_dep = require_permission(*required_permissions)

    async def _dep(
        request: Request,
        auth: AuthContext = Depends(permission_dep),
        db: Session = Depends(get_db),
    ) -> AuthContext:
        # Imported here: the helper lives with the applications routes, which
        # import the auth dependencies, so a module-level import would cycle.
        from app.fastapi_app.routers.organizations import app_enabled_for_org

        raw = request.path_params.get("org_id") or request.path_params.get("organization_id")
        org_id = UUID(str(raw)) if raw else auth.active_organization_id
        if not org_id or not app_enabled_for_org(db, org_id, app_key):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "app_not_enabled",
                    "message": f"The {app_key} app is not enabled for this organization",
                    "app_key": app_key,
                },
            )
        return auth

    return _dep
