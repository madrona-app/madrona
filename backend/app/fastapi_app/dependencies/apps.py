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

A person's role in the app (an app role, AppRoleAssignment) decides the app's
own permissions here when they have one: someone who is a Cataloger in
Library has a Cataloger's ``library.*`` permissions there, whatever their
organization role, which still gives every other permission. Without one,
their organization role decides, as everywhere. Platform admins
are checked as by ``require_permission`` (bypass, or the role they test as).
"""

from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.rls import set_rls_context_for_session
from app.fastapi_app.dependencies.auth import (
    AuthContext,
    _is_platform_admin,
    assert_organization_usable,
    require_auth,
    require_permission,
)


def require_app_permission(app_key: str, *required_permissions):
    """
    Dependency factory: ``require_permission(*required_permissions)`` plus a
    check that the organization has ``app_key`` enabled (and that this
    deployment can serve it). Raises 403 ``app_not_enabled`` otherwise.
    Platform admins are not exempt: an app that is off is off for everyone.
    """
    by_organization_role = require_permission(*required_permissions)
    keys = {getattr(p, "value", p) for p in required_permissions}

    async def _dep(
        request: Request,
        auth: AuthContext = Depends(require_auth),
        db: Session = Depends(get_db),
    ) -> AuthContext:
        # Imported here: the helper lives with the applications routes, which
        # import the auth dependencies, so a module-level import would cycle.
        from app.fastapi_app.routers.organizations import app_enabled_for_org
        from app.services.rbac_service import (
            APP_ROLE_ENFORCED,
            app_role_override_id,
            get_user_permissions,
            with_app_roles,
        )

        raw = request.path_params.get("org_id") or request.path_params.get("organization_id")
        org_id = UUID(str(raw)) if raw else auth.active_organization_id
        role_id = None
        if org_id and app_key in APP_ROLE_ENFORCED and not _is_platform_admin(db, auth.user_id):
            role_id = app_role_override_id(auth.user_id, org_id, app_key, session=db)
        if role_id is None:
            auth = await by_organization_role(request=request, auth=auth, db=db)
        else:
            assert_organization_usable(db, org_id)
            # The app's own permissions from the app role, the rest from the
            # organization role: what GET /me says they may do.
            granted = with_app_roles(get_user_permissions(auth.user_id, org_id, session=db), auth.user_id, org_id,
                                     session=db)
            if not granted & keys:
                raise HTTPException(status_code=403, detail={
                    "code": "forbidden",
                    "message": f"This action requires one of: {', '.join(sorted(keys))}",
                })
            # As require_permission does: scope the session to the route's
            # organization when it isn't the active one.
            if org_id != auth.active_organization_id:
                set_rls_context_for_session(db, str(org_id), str(auth.user_id))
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
