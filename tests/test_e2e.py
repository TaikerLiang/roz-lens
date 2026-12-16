"""The real interface in a real browser."""
from conftest import PROJECT


def open_mr(page):
    page.get_by_role("button", name="Retry temporary card failures").first.click()
    page.locator(".workbench").wait_for()


def open_file(page, name):
    page.get_by_role("treeitem", name=name, exact=True).click()
    page.locator(".monaco-editor .view-line").first.wait_for()


def test_open_by_link_and_read_the_diff(app, visit):
    page = visit(app)
    page.fill("#mr-url", f"https://gitlab.demo.example/{PROJECT}/-/merge_requests/42/diffs")
    page.get_by_role("button", name="Open", exact=True).click()
    page.locator(".workbench").wait_for()
    open_file(page, "PaymentService.java")
    assert page.locator(".pane[data-side=old]").get_by_text("gateway.charge(request.cardToken()").count()
    assert page.locator(".pane[data-side=new]").get_by_text("chargeWithRetry(request)").count()
    page.get_by_role("radio", name="Unified").click()
    page.locator(".pane[data-side=unified] .row-del").first.wait_for()
    page.get_by_role("radio", name="Full file").click()
    page.locator(".pane[data-side=file] .row-add").first.wait_for()
    assert not page.locator(".row-del").count()
