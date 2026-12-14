"""Permissions are wired consistently across the app: every API route needs a sign-in (except the few that can't),
the web menu only names permissions and scopes that exist, and the default roles only grant what Settings → Roles
can grant. These catch a new route or menu item added without access control."""

import re
from pathlib import Path

from fastapi.routing import APIRoute

from app.main import app
from app.modules.auth.api import current_user
from app.modules.rbac.defaults import DEFAULT_ROLES, DEPARTMENT_MANAGER_GRANTS, RESTRICTED_GRANTS
from app.modules.rbac.permissions import PERMISSIONS, Scope

NAV = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "nav.ts"
# The public website reads the display name (and only that) from /public/company, and its contact form posts to
# /public/contact (limited per IP address).
OPEN_ROUTES = {
    ("POST", "/auth/login"),
    ("GET", "/api/health"),
    ("GET", "/api/health/ready"),
    ("GET", "/public/company"),
    ("POST", "/public/contact"),
}


def _routes(routes, prefix: str = ""):  # type: ignore[no-untyped-def]
    for r in routes:
        if isinstance(r, APIRoute):
            yield (r.path if r.path.startswith("/api") else prefix + r.path), r
        elif hasattr(r, "original_router"):
            inner = r.original_router
            yield from _routes(inner.routes, prefix + getattr(inner, "prefix", ""))


def _needs_sign_in(dep) -> bool:  # type: ignore[no-untyped-def]
    return dep.call is current_user or any(_needs_sign_in(d) for d in dep.dependencies)


def test_every_api_route_needs_a_sign_in() -> None:
    routes = list(_routes(app.routes))
    assert len(routes) > 150  # the walk found the app's routes
    open_ = sorted(
        f"{m} {path}"
        for path, r in routes
        for m in r.methods
        if not _needs_sign_in(r.dependant) and not any(m == om and path.endswith(op) for om, op in OPEN_ROUTES)
    )
    assert not open_, "Routes reachable without signing in:\n" + "\n".join(open_)


def test_the_menu_names_real_permissions_and_scopes() -> None:
    source = NAV.read_text(encoding="utf-8")
    named = re.findall(r"anyOf: \[([^\]]*)\]", source)
    entries = [e.strip().strip('"') for group in named for e in group.split(",") if e.strip()]
    entries += re.findall(r'allScope: "([^"]+)"', source)
    assert entries
    for entry in entries:
        key, _, scope = entry.partition(":")
        assert key in PERMISSIONS, f"nav.ts names unknown permission {key!r}"
        assert PERMISSIONS[key].assignable or key in RESTRICTED_GRANTS, f"{key!r} can't be given through a role"
        if scope:
            # "department" comes with managing a department (rbac/defaults.py), not through a role.
            given = Scope(scope) == Scope.DEPARTMENT and DEPARTMENT_MANAGER_GRANTS.get(key) == Scope.DEPARTMENT
            assert given or Scope(scope) in PERMISSIONS[key].scopes, f"{key!r} has no {scope!r} scope"


def test_default_roles_only_grant_what_settings_roles_can() -> None:
    for role in DEFAULT_ROLES:
        for key, scope in role["grants"].items():
            perm = PERMISSIONS[key]
            assert perm.assignable, f"{role['key']} grants {key}, which isn't offered under Settings → Roles"
            assert scope in perm.scopes, f"{role['key']} grants {key} with scope {scope}, not one of {perm.scopes}"


def test_every_permission_is_offered_or_given_automatically() -> None:
    for key, perm in PERMISSIONS.items():
        assert perm.assignable or key in RESTRICTED_GRANTS, f"{key} can be neither granted nor is given automatically"
        assert perm.label and perm.group, key
