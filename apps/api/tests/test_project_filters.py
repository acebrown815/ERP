"""The projects list narrows by customer, by type and by project manager."""

import httpx

from tests.factories import category_id, customer, employee, project

API = "/api/v1"


async def test_projects_filter_by_customer_type_and_manager(admin: httpx.AsyncClient) -> None:
    pm = await employee("Manager M")
    acme = await customer("Acme")
    globex = await customer("Globex")
    await project("Acme Site", acme, [], manager_id=pm)
    await project("Acme App", acme, [], ptype="mobile_development")
    await project("Globex Site", globex, [])

    async def names(**params: str) -> set[str]:
        res = await admin.get(f"{API}/projects", params=params)
        assert res.status_code == 200, res.text
        return {p["name"] for p in res.json()["items"]}

    assert await names(customer_party_id=acme) == {"Acme Site", "Acme App"}
    mobile = await category_id("project_type", "mobile_development")
    assert await names(project_type_category_id=mobile) == {"Acme App"}
    web = await category_id("project_type", "web_development")
    assert await names(customer_party_id=acme, project_type_category_id=web) == {"Acme Site"}
    assert await names(manager_employee_id=pm) == {"Acme Site"}
