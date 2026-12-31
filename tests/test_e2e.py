"""The real interface in a real browser."""
import pytest
from conftest import PROJECT


def open_mr(page):
    page.get_by_role("button", name="Retry temporary card failures").first.click()
    page.locator(".workbench").wait_for()


def open_file(page, name):
    page.get_by_role("tree", name="Changed files").get_by_role("treeitem", name=name, exact=True).click()
    page.locator(".monaco-editor .view-line").first.wait_for()
    page.wait_for_timeout(300)


def number(page, side, line):
    return page.locator(f".pane[data-side={side}] .line-numbers").filter(has_text=__import__("re").compile(rf"^\s*{line}\s*$")).first


def test_full_review_survives_a_restart(start, visit):
    app = start()
    page = visit(app)
    page.fill("#mr-url", f"https://gitlab.demo.example/{PROJECT}/-/merge_requests/42/diffs")
    page.get_by_role("button", name="Open", exact=True).click()
    page.get_by_text("Pipeline 942").wait_for()
    open_file(page, "PaymentService.java")
    assert page.locator(".pane[data-side=new]").get_by_text("chargeWithRetry(request)").count()
    page.get_by_role("radio", name="Unified").click()
    page.locator(".pane[data-side=unified] .row-del").first.wait_for()
    page.get_by_role("radio", name="Full file").click()
    page.locator(".pane[data-side=file] .row-add").first.wait_for()
    assert not page.locator(".row-del").count()
    page.get_by_role("radio", name="Side by side").click()

    # search opens the right line of the whole file
    page.keyboard.press("Control+Shift+F")
    page.keyboard.type("pending_refund")
    page.keyboard.press("Enter")
    page.get_by_text("No matches.").wait_for()
    page.get_by_label("Search all files").fill("attempt++")
    page.keyboard.press("Enter")
    page.locator(".hit").click()
    page.locator(".row-picked").wait_for()

    # quick open, then draft on a range
    page.keyboard.press("Control+p")
    page.keyboard.type("reconc")
    page.get_by_role("option", name="reconcile.py").wait_for()
    page.keyboard.press("Enter")
    number(page, "new", 9).click()
    page.get_by_role("article", name="New draft").wait_for()
    number(page, "new", 11).click(modifiers=["Shift"])
    page.get_by_text("New draft on lines 9–11").wait_for()
    page.get_by_label("Draft comment").fill("Is **this** right?")
    page.get_by_text("Saved on this computer").wait_for()
    page.get_by_role("button", name="Done").click()
    page.locator(".inset").get_by_role("article", name="Draft on lines 9–11").wait_for()
    page.keyboard.press("v")
    page.get_by_role("tab", name="Changes (13)").click()
    page.get_by_text("1 of 13 viewed").wait_for()
    page.wait_for_timeout(700)
    assert {m for m, _ in app.service.demo.requests} == {"GET"}
    app.stop()

    again = visit(start())
    open_mr(again)
    again.locator(".inset").get_by_role("article", name="Draft on lines 9–11").wait_for()
    assert again.locator(".tab.selected").inner_text().startswith("reconcile.py") and again.locator(".tab").count() == 4
    again.get_by_text("1 of 13 viewed").wait_for()


def test_draft_is_saved_without_pressing_done(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    number(page, "old", 9).click()
    page.get_by_label("Draft comment").fill("Closing the tab at once")
    page.get_by_role("button", name="Close tools/reconcile.py").click()
    page.get_by_role("tab", name="My drafts (1)").click()
    page.locator(".brief").get_by_text("Closing the tab at once").wait_for()
    page.get_by_role("button", name="reconcile.py:9").click()
    card = page.locator(".inset").get_by_role("article", name="Draft on line 9 (old version)")
    card.get_by_role("button", name="Edit").click()
    card.get_by_label("Draft comment").fill("Edited")
    card.get_by_role("button", name="Done").click()
    card.get_by_text("Edited").wait_for()
    page.on("dialog", lambda d: d.accept())
    card.get_by_role("button", name="Delete").click()
    page.get_by_role("tab", name="My drafts (0)").wait_for()


def test_lines_that_cannot_take_a_comment_say_why(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "PaymentService.java")
    number(page, "new", 1).click()
    page.get_by_text("only accepts comments on changed lines").wait_for()
    assert not page.get_by_label("Draft comment").count()
    page.get_by_role("button", name="Write a general draft").first.click()
    page.get_by_role("tab", name="My drafts (0)").wait_for()
    open_file(page, "rates.csv")
    page.get_by_text("truncated this file's diff").wait_for()
    number(page, "new", 2).click()
    assert not page.get_by_label("Draft comment").count()
    open_file(page, "contacts.md")
    page.get_by_text("Renamed without other changes").wait_for()


def test_sides_stay_aligned_around_insets(app, visit):
    page = visit(app)
    open_mr(page)
    page.get_by_role("button", name="PaymentService.java:60").click()
    page.locator(".inset .thread").wait_for()
    page.wait_for_timeout(500)
    y = lambda side, text: page.locator(f".pane[data-side={side}] .view-line").filter(has_text=text).first.bounding_box()["y"]  # noqa: E731
    both = "private void validate".replace(" ", " ")
    assert abs(y("old", both) - y("new", both)) <= 1
    card, after = page.locator(".inset").first.bounding_box(), page.locator(".pane[data-side=new] .view-line").filter(has_text="return response;").first.bounding_box()
    assert card["y"] + card["height"] <= after["y"] + 20


def test_hostile_comment_is_inert(app, visit):
    page = visit(app)  # the fixture fails the test on any request to another server
    open_mr(page)
    card = page.locator(".thread").filter(has_text="Can you check this?")
    card.wait_for()
    assert page.evaluate("window.PWNED") is None and page.locator("body").is_visible()
    assert card.locator(".markdown").locator("img, script, style, iframe, form, input, button, [onclick], [style]").count() == 0
    hrefs = card.locator(".markdown a").evaluate_all("els => els.map(e => [e.getAttribute('href'), e.rel])")
    assert [h for h, _ in hrefs if h] == ["https://tracker.example/chart.png"] and all("noopener" in r for _, r in hrefs)


def test_new_version_and_commits(start, visit):
    a = start()
    with a.client() as c:
        c.post("/api/open", json={"project": PROJECT, "iid": 42})
    a.stop()
    page = visit(start(new_revision=True))
    open_mr(page)
    page.get_by_role("button", name="Open version 2").click()
    page.get_by_text("Commits (5)").wait_for()
    assert not page.get_by_text("A different version is now the latest").count()
    page.get_by_role("button", name="Send an idempotency key when retrying").click()
    tree = page.get_by_role("tree", name="Changed files")
    tree.get_by_role("treeitem", name="CardGateway.java").wait_for()
    open_file(page, "PaymentService.java")  # also changed by an earlier commit
    page.get_by_text("Drafts are not available here").wait_for()


def test_whitespace_keyboard_and_dialogs(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "application.yml")
    removed = page.locator(".pane[data-side=old] .row-del").count()
    page.get_by_label("Ignore whitespace").check()
    page.wait_for_function("n => document.querySelectorAll('.pane[data-side=old] .row-del').length < n", arg=removed)
    page.keyboard.press("]")
    page.locator(".tab.selected", has_text="logo.png").wait_for()
    page.get_by_text("This is a binary file.").wait_for()
    page.keyboard.press("?")
    page.get_by_role("heading", name="Keyboard shortcuts").wait_for()
    page.keyboard.press("Escape")
    page.get_by_role("heading", name="Keyboard shortcuts").wait_for(state="hidden")
    open_file(page, "RetryPolicy.java")  # added: the old side is empty
    page.locator(".pane[data-side=new] .view-line").nth(3).click()
    page.keyboard.press("c")
    page.get_by_label("Draft comment").wait_for()
    page.keyboard.press("Escape")
    page.get_by_label("Draft comment").wait_for(state="hidden")


@pytest.mark.parametrize("status,words", [(401, "rejected the token"), (429, "limiting requests")])
def test_gitlab_problems_leave_the_diff_usable(app, visit, status, words):
    app.service.demo.overrides[f"/projects/{PROJECT}/merge_requests/42/discussions"] = status
    page = visit(app)
    page.problems = type("Expected", (list,), {"append": lambda self, x: "502" in x or list.append(self, x)})()
    open_mr(page)
    page.get_by_role("alert").get_by_text(words).wait_for()
    open_file(page, "PaymentService.java")


def write_on(page, side, line, text):
    number(page, side, line).click()
    page.get_by_label("Draft comment").fill(text)


def drafts(app):
    return [(d["end_line"], d["body"]) for d in app.service.drafts(1)]


def test_restart_while_writing_loses_nothing(app, visit):
    page = visit(app)
    page.problems = type("Expected", (list,), {"append": lambda self, x: "401" in x or list.append(self, x)})()
    open_mr(page)
    open_file(page, "reconcile.py")
    number(page, "new", 9).click()
    page.get_by_label("Draft comment").wait_for()
    app.app.state.access.renew()  # what a restart does to the browser's session
    page.keyboard.type("Written while the server restarted")
    page.get_by_text("Saved on this computer").wait_for()
    assert page.get_by_label("Draft comment").input_value() == "Written while the server restarted"
    assert drafts(app) == [(9, "Written while the server restarted")]


def test_the_tab_names_the_merge_request_and_the_app(app, visit):
    page = visit(app)
    assert page.title() == "Roz Lens" and page.locator(".brand img").evaluate("i => i.complete && i.naturalWidth > 0")
    open_mr(page)
    page.wait_for_function("document.title.startsWith('!42 ') && document.title.endsWith(' · Roz Lens')")
    assert not page.locator(".brand").count()  # no logo in the review workspace
    page.goto(app.url + "/#/")
    page.get_by_label("Open a merge request").wait_for()
    assert page.title() == "Roz Lens"


def test_review_panel_collapses_and_keeps_what_is_written(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    panel, code = page.get_by_role("complementary", name="Review"), page.locator("main.centre")
    panel.get_by_role("button", name="Reply").first.click()
    panel.get_by_role("textbox").first.fill("half a reply")
    before, editor = code.bounding_box()["width"], page.locator("main.centre .monaco-editor").first
    narrow = editor.bounding_box()["width"]
    panel.get_by_role("button", name="Collapse the review panel").click()
    panel.get_by_role("button", name="Expand the review panel").wait_for()
    assert code.bounding_box()["width"] > before + 300 and not panel.get_by_role("tab").count()
    page.wait_for_timeout(300)
    assert editor.bounding_box()["width"] > narrow + 100  # the code uses the room, on each side of the comparison
    page.reload()  # the choice is remembered
    panel.get_by_role("button", name="Expand the review panel").wait_for()
    panel.get_by_role("button", name="Expand the review panel").click()
    panel.get_by_role("button", name="Reply").first.click()
    panel.get_by_role("textbox").first.fill("half a reply")
    panel.get_by_role("button", name="Collapse the review panel").click()
    panel.get_by_role("button", name="Expand the review panel").wait_for()
    page.keyboard.press("Enter")  # the button keeps the focus
    panel.get_by_role("button", name="Collapse the review panel").wait_for()
    assert panel.get_by_role("textbox").first.input_value() == "half a reply"


def test_the_two_sides_can_be_resized(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    divider, old = page.get_by_role("separator", name="Resize the two sides"), page.locator(".pane[data-side=old]")
    code = lambda: old.locator(".monaco-editor").bounding_box()["width"]  # noqa: E731
    half, total = old.bounding_box()["width"], page.locator(".compare").bounding_box()["width"]

    def drag(by):
        box = divider.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + 200
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + by, y, steps=5)
        page.mouse.up()
        page.wait_for_timeout(300)
    drag(150)
    assert old.bounding_box()["width"] > half + 140 and code() > half + 140  # the editor follows the new width
    divider.focus()
    page.keyboard.press("ArrowLeft")
    wide = old.bounding_box()["width"]
    assert half + 100 < wide < half + 140
    drag(total)  # far past the edge: the new side keeps a fifth
    assert divider.get_attribute("aria-valuenow") == "80"
    page.reload()  # the ratio is remembered, for every file
    open_file(page, "PaymentService.java")
    assert abs(old.bounding_box()["width"] - total * 0.8) < 3
    divider.dblclick()  # back to half and half
    page.wait_for_timeout(300)
    assert abs(old.bounding_box()["width"] - half) < 2 and abs(code() - half) < 2 and divider.get_attribute("aria-valuenow") == "50"
    page.get_by_role("radio", name="Unified").click()
    page.locator(".pane[data-side=unified]").wait_for()
    assert not divider.count()


def select(page, side, first, last):
    """Drags the mouse from the line that contains first to the line that contains last."""
    line = lambda text: page.locator(f".pane[data-side={side}] .view-line").filter(has_text=text).first.bounding_box()  # noqa: E731
    a, b, code = line(first), line(last), page.locator(f".pane[data-side={side}] .monaco-scrollable-element").first.bounding_box()
    page.mouse.move(code["x"] + 40, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(code["x"] + 160, b["y"] + b["height"] / 2, steps=5)
    page.mouse.up()


def on_top(page, side, text):
    """Which of the selection and the row colours is painted uppermost, under the text, in the middle of the selection on that line."""
    y = page.locator(f".pane[data-side={side}] .view-line").filter(has_text=text).first.bounding_box()
    return page.evaluate("""([side, y]) => {
      const pane = document.querySelector(`.pane[data-side=${side}]`), code = pane.querySelector('.monaco-scrollable-element').getBoundingClientRect()
      const s = [...pane.querySelectorAll('.view-overlays .selected-text')].map(e => e.getBoundingClientRect()).find(r => r.top <= y && y < r.bottom)
      if (!s) return 'nothing selected'
      const x = (Math.max(s.left, code.left) + Math.min(s.right, code.right)) / 2
      return document.elementsFromPoint(x, y).find(e => e.matches('.view-overlays :is(.selected-text, .row-add, .row-del, .row-picked)'))?.className ?? 'nothing painted'
    }""", [side, y["y"] + y["height"] / 2])


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_selected_code_shows_on_changed_lines(app, visit, scheme):
    # The +/- and picked row colours share Monaco's layer with the selection and used to cover it (#21).
    page = visit(app, color_scheme=scheme)
    page.set_viewport_size({"width": 1440, "height": 1100})  # a drag that ends over the scroll bar would scroll sideways
    open_mr(page)
    open_file(page, "reconcile.py")
    number(page, "new", 29).click()  # a draft composer picks an added line
    page.get_by_label("Draft comment").wait_for()
    select(page, "old", "return result", "print(f")
    for text in ("return result", "report(result)", "for order_id, left", "print(f"):
        assert "selected-text" in on_top(page, "old", text), text
    select(page, "new", "return result", "out(f")
    assert page.locator(".pane[data-side=new] .view-overlays .row-picked").count() == 1
    for text in ("report(result, out", "if not result", "for order_id, left", "out(f"):
        assert "selected-text" in on_top(page, "new", text), text
    assert not page.locator(".view-overlays .monaco-editor-background").count()  # rounded inner corners would show the editor colour over a row
    page.get_by_role("radio", name="Unified").click()
    page.locator(".pane[data-side=unified]").wait_for()
    page.wait_for_timeout(300)
    select(page, "unified", "return result", "out(f")
    for text in ("report(result)", "report(result, out", "for order_id, left", "out(f"):
        assert "selected-text" in on_top(page, "unified", text), text
    page.get_by_role("radio", name="Full file").click()
    page.locator(".pane[data-side=file]").wait_for()
    page.wait_for_timeout(300)
    select(page, "file", "return result", "out(f")
    for text in ("report(result, out", "for order_id, left", "out(f"):
        assert "selected-text" in on_top(page, "file", text), text


def test_brackets_are_never_coloured(app, visit):
    """Bracket colours are off, also after Monaco resets every model's options, which it does whenever an editor is created or changed."""
    page = visit(app)
    open_mr(page)
    coloured = lambda: page.locator(".monaco-editor [class*='bracket-highlighting-']").count()  # noqa: E731
    for name in ("reconcile.py", "PaymentService.java"):
        open_file(page, name)
        page.wait_for_timeout(500)
        assert coloured() == 0, name
    page.get_by_role("button", name="Larger code").click()  # changes the options of every editor
    page.get_by_role("radio", name="Unified").click()
    page.locator(".pane[data-side=unified] .view-line").first.wait_for()
    page.wait_for_timeout(500)
    assert coloured() == 0


def test_typing_without_a_pause_is_saved(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    number(page, "new", 9).click()
    page.get_by_label("Draft comment").press_sequentially("no pause at all " * 2, delay=60)
    assert len(drafts(app)) == 1


def test_open_editor_survives_redraws(app, visit):
    page = visit(app)
    open_mr(page)
    page.get_by_role("tab", name="My drafts (0)").click()
    page.get_by_role("button", name="Write a general draft").click()
    page.get_by_label("Draft comment").fill("general text")
    page.get_by_role("tab", name="My drafts (1)").wait_for()
    page.get_by_role("tab", name="Discussions").click()
    page.get_by_role("tab", name="My drafts (1)").click()
    assert page.get_by_label("Draft comment").input_value() == "general text"
    page.get_by_role("button", name="Done").click()
    open_file(page, "reconcile.py")
    write_on(page, "new", 9, "inline text")
    page.get_by_role("tab", name="My drafts (2)").wait_for()
    page.get_by_label("Ignore whitespace").check()
    page.wait_for_timeout(800)
    assert page.get_by_label("Draft comment").input_value() == "inline text"


def test_changing_lines_while_writing(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    write_on(page, "new", 9, "extended")
    number(page, "new", 11).click(modifiers=["Shift"])  # before anything was saved
    page.get_by_text("New draft on lines 9–11").wait_for()
    page.get_by_text("Saved on this computer").wait_for()
    assert page.get_by_label("Draft comment").input_value() == "extended" and drafts(app) == [(11, "extended")]
    number(page, "new", 12).click(modifiers=["Shift"])  # and after
    page.get_by_text("New draft on lines 9–12").wait_for()
    page.wait_for_timeout(900)
    assert drafts(app) == [(12, "extended")]
    write_on(page, "new", 7, "second")  # a plain click starts another draft and keeps the first
    page.locator(".inset").get_by_role("article", name="Draft on lines 9–12").wait_for()
    page.wait_for_timeout(900)
    assert drafts(app) == [(12, "extended"), (7, "second")]


def first_line(page):
    return page.evaluate("Math.min(...[...document.querySelectorAll('.pane[data-side=new] .line-numbers')].filter(e => e.getBoundingClientRect().top >= e.closest('.pane').getBoundingClientRect().top - 1).map(e => +e.innerText))")


def test_reading_position_stays_put(app, visit):
    with app.client() as c:
        c.post("/api/open", json={"project": PROJECT, "iid": 42})
        path = "src/main/java/com/acme/checkout/payment/SettlementSteps.java"
        for n in (5, 9, 14, 20):
            assert c.post("/api/revisions/1/drafts", json=dict(body="x\n\n" * 5, path=path, start=dict(side="new", line=n), end=dict(side="new", line=n))).status_code == 201
    page = visit(app)
    open_mr(page)
    page.get_by_role("tab", name="My drafts (4)").click()
    page.get_by_role("button", name="SettlementSteps.java:20").click()  # a jump, which must not repeat
    page.locator(".inset .draft").first.wait_for()
    page.wait_for_timeout(800)
    card = page.locator(".inset").filter(visible=True).last.bounding_box()
    page.mouse.move(card["x"] + 40, card["y"] + 20)  # the wheel also works over a card
    start = first_line(page)
    page.mouse.wheel(0, 700)
    page.wait_for_timeout(500)
    assert first_line(page) > start
    for _ in range(3):
        page.mouse.wheel(0, 1500)
        page.wait_for_timeout(200)
    page.wait_for_timeout(900)
    before = first_line(page)
    assert before > 24
    for _ in range(3):
        page.get_by_role("tab", name="Overview").click()
        page.get_by_role("tab", name="SettlementSteps.java").click()
        page.wait_for_timeout(700)
    assert abs(first_line(page) - before) <= 1


def test_full_file_can_be_chosen_after_a_jump_to_a_removed_line(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    write_on(page, "old", 9, "on a removed line")
    page.get_by_role("button", name="Done").click()
    page.get_by_role("tab", name="My drafts (1)").click()
    page.get_by_role("button", name="reconcile.py:9").click()
    page.get_by_role("radio", name="Full file").click()
    page.wait_for_timeout(800)
    assert page.locator(".pane[data-side=file]").count() == 1
    page.get_by_text("1 comment is on removed lines").wait_for()


def test_comments_show_in_a_single_commit(app, visit):
    page = visit(app)
    open_mr(page)
    page.get_by_role("button", name="Ignore unsettled rows and subtract refunds").click()
    open_file(page, "reconcile.py")
    assert "Commit" in page.locator(".toolbar .tag").inner_text()
    page.locator(".inset .thread").get_by_text("Is that intended?").wait_for()
    write_on(page, "new", 11, "drafted from the commit view")  # the commit shows the same file, so drafting works too
    page.get_by_text("Saved on this computer").wait_for()
    assert drafts(app) == [(11, "drafted from the commit view")]


def test_reply_goes_to_gitlab_only_when_sent(app, visit):
    page = visit(app)
    open_mr(page)
    page.get_by_role("button", name="PaymentService.java:60").click()
    card = page.locator(".inset .thread")
    card.get_by_role("button", name="Reply").click()
    card.get_by_label("Reply").fill("Added the key in the next commit.")
    page.get_by_role("tab", name="Overview").click()  # leaving the file keeps what was typed
    page.get_by_role("tab", name="PaymentService.java").click()
    assert {m for m, _ in app.service.demo.requests} == {"GET"} and card.get_by_label("Reply").input_value() == "Added the key in the next commit."
    card.get_by_role("button", name="Send to GitLab").click()
    card.locator(".note").get_by_text("Added the key in the next commit.").wait_for()
    assert sum(m == "POST" for m, _ in app.service.demo.requests) == 1 and not card.get_by_label("Reply").count()


def test_send_a_draft_then_resolve_edit_and_delete(app, visit):
    page = visit(app)
    page.on("dialog", lambda d: d.accept())
    open_mr(page)
    open_file(page, "reconcile.py")
    write_on(page, "new", 11, "Why the sign?")
    page.locator(".inset").get_by_role("button", name="Send to GitLab").click()  # straight from the editor
    thread = page.locator('.inset article[aria-label="Discussion started by You"]')
    thread.get_by_text("Why the sign?").wait_for()
    page.get_by_role("tab", name="My drafts (0)").wait_for()
    assert not page.get_by_label("Draft comment").count()
    thread.get_by_role("button", name="Edit").click()
    thread.get_by_label("Edit comment").fill("Why the minus sign?")
    thread.get_by_role("button", name="Save to GitLab").click()
    thread.get_by_text("Why the minus sign?").wait_for()
    thread.get_by_role("button", name="Resolve").click()
    page.locator(".inset").get_by_role("button", name="Resolved discussion by You").wait_for()
    write_on(page, "new", 7, "saved for later")
    page.locator(".inset").get_by_role("button", name="Done").click()
    page.get_by_role("tab", name="My drafts (1)").click()
    page.get_by_role("complementary", name="Review").get_by_role("button", name="Send to GitLab").click()  # and from the list
    page.get_by_role("tab", name="My drafts (0)").wait_for()
    mine = page.locator(".inset .thread").filter(has_text="saved for later")
    mine.get_by_role("button", name="Delete").click()
    mine.wait_for(state="hidden")
    assert [m for m, _ in app.service.demo.requests if m != "GET"] == ["POST", "PUT", "PUT", "POST", "DELETE"]


def test_new_version_appears_without_reloading(app, visit):
    page = visit(app)
    page.clock.install()
    open_mr(page)
    open_file(page, "reconcile.py")
    page.keyboard.press("v")
    app.service.demo.v2 = True
    page.clock.fast_forward(61_000)
    page.get_by_role("button", name="Fetch the new version").click()
    assert page.locator(".tab.selected").inner_text().startswith("reconcile.py")  # the reader was not moved
    page.get_by_role("button", name="Open version 2").click()
    page.get_by_text("1 of 14 viewed").wait_for()


def test_compare_versions_blame_and_history(start, visit):
    a = start()
    with a.client() as c:
        c.post("/api/open", json={"project": PROJECT, "iid": 42})
    a.stop()
    page = visit(start(new_revision=True))
    open_mr(page)
    page.get_by_role("button", name="Open version 2").click()
    page.get_by_text("Commits (5)").wait_for()
    page.get_by_label("Show changes from").select_option(label="Since version 1")
    tree = page.get_by_role("tree", name="Changed files")
    tree.get_by_role("treeitem", name="CardGateway.java").wait_for()
    assert tree.get_by_role("treeitem").filter(has_text=".").count() == 2
    open_file(page, "CardGateway.java")
    assert page.locator(".toolbar .tag").inner_text().startswith("Since ") and page.locator(".pane[data-side=new] .row-add").count() > 0
    page.get_by_role("tab", name="All files").click()
    page.keyboard.press("Control+p")
    page.keyboard.type("reconc")
    page.keyboard.press("Control+Enter")  # the whole file
    page.get_by_role("button", name="Blame").click()
    page.locator(".line-numbers").filter(has_text="Priya Raman").first.wait_for()
    assert page.locator(".line-numbers").filter(has_text="Mina Okafor").count() < 6  # named once per run of lines, not on every line
    page.get_by_role("button", name="History").click()
    page.get_by_role("button", name="Checkout service").click()
    page.locator(".toolbar .tag", has_text="Commit ").wait_for()
    page.locator(".pane[data-side=new] .row-add").first.wait_for()


def word(page, line_text, text, side="new"):
    """A piece of code on screen, to click or hover: the text inside the line that contains line_text. Monaco may draw it in one piece with its neighbours."""
    line = page.locator(f".pane[data-side={side}] .view-line").filter(has_text=line_text).first
    piece = line.locator("span > span").filter(has_text=text).last
    box = piece.evaluate("(e, t) => { const r = document.createRange(), n = e.firstChild, i = n.textContent.indexOf(t); r.setStart(n, i); r.setEnd(n, i + t.length); const a = r.getBoundingClientRect(), b = e.getBoundingClientRect(); return { x: a.x - b.x + a.width / 2, y: a.y - b.y + a.height / 2 } }", text)
    return type("Word", (), {"click": lambda _, **k: piece.click(position=box, **k), "hover": lambda _, **k: piece.hover(position=box, **k)})()


def cursor(page, line_text, right, side="new"):
    """Puts the text cursor on a line, that many characters after its first one."""
    page.locator(f".pane[data-side={side}] .view-line").filter(has_text=line_text).first.click(position={"x": 20, "y": 8})  # a line is wider than the pane
    page.keyboard.press("Home")
    for _ in range(right):
        page.keyboard.press("ArrowRight")


def test_code_navigation(start, visit, tmp_path):
    import os
    from pathlib import Path

    from conftest import TOOLS

    from review_workbench import sandbox
    if sandbox.self_test(Path(os.path.realpath(tmp_path)) / "check") or not (TOOLS["node"] and Path(TOOLS["python_server"]).is_file()):
        pytest.skip("needs a working sandbox, node and the Python language server from npm")
    app = start(navigation=True)
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    cursor(page, "return totals", 9)
    page.keyboard.press("F12")  # one definition: go straight to it
    page.locator(".tab.selected", has_text="reconcile.py file").wait_for()
    page.locator(".pane[data-side=file] .row-picked").wait_for()
    assert page.locator(".pane[data-side=file] .view-line").filter(has_text="totals = defaultdict(Decimal)").count() == 1
    assert page.get_by_role("button", name="Go forward").is_disabled()
    page.keyboard.press("Alt+ArrowLeft")  # back to the line the jump started from, in the diff
    page.locator(".tab.selected").filter(has_not_text="file").filter(has_text="reconcile.py").wait_for()
    page.locator(".pane[data-side=new] .row-picked").first.wait_for()
    assert page.locator(".pane[data-side=new] .view-line").filter(has_text="return totals").count() == 1
    page.keyboard.press("Alt+ArrowRight")
    page.locator(".tab.selected", has_text="reconcile.py file").wait_for()
    page.get_by_role("button", name="Go back").click()
    page.locator(".tab.selected").filter(has_not_text="file").wait_for()
    page.get_by_role("button", name="Go forward").click()
    page.locator(".tab.selected", has_text="reconcile.py file").wait_for()
    cursor(page, "for row in rows", 5, side="file")
    page.keyboard.press("Shift+F12")
    found = page.get_by_role("region", name="References")
    found.get_by_text("4 in this project").wait_for()
    found.get_by_role("button").filter(has_text="reconcile.py:11").click()
    found.get_by_role("button", name="Close").click()
    word(page, "from decimal import Decimal", "Decimal", side="file").click(modifiers=["ControlOrMeta"])  # a library: said, not guessed
    page.get_by_role("region", name="Definition").get_by_text("1 is outside this project").wait_for()
    word(page, "def differences", "differences", side="file").hover()
    page.locator(".monaco-hover").get_by_text("differences").first.wait_for()
    page.get_by_role("button", name="Outline").click()
    outline = page.get_by_role("region", name="Outline")
    outline.get_by_role("button").filter(has_text="report").click()
    assert outline.get_by_role("button").count() == 3
    page.keyboard.press("ControlOrMeta+Shift+f")
    page.get_by_label("Search for").select_option(label="Python symbols")
    page.get_by_label("Symbol name").fill("load")
    page.keyboard.press("Enter")
    page.get_by_role("button").filter(has_text="load_settlements").click()
    page.get_by_role("button", name="Keyboard shortcuts").click()
    page.get_by_text("Go to definition").wait_for()


def test_navigation_is_not_offered_when_off(app, visit):
    page = visit(app)
    open_mr(page)
    page.keyboard.press("ControlOrMeta+p")
    page.keyboard.type("reconc")
    page.keyboard.press("Control+Enter")
    page.get_by_role("button", name="Blame").wait_for()
    assert not page.get_by_role("button", name="Outline").count()
    page.keyboard.press("ControlOrMeta+Shift+f")
    page.get_by_label("Search all files").wait_for()
    assert not page.get_by_label("Search for").count()


def test_command_palette_and_next_unviewed_or_discussion(app, visit):
    page = visit(app)
    open_mr(page)
    selected = lambda: page.locator(".tab.selected").inner_text().split("\n")[0].strip()  # noqa: E731
    page.keyboard.press("u")  # the first file in the tree
    page.locator(".tab.selected", has_text="contacts.md").wait_for()
    page.keyboard.press("v")
    page.keyboard.press("u")
    page.locator(".tab.selected", has_text="payments-runbook.md").wait_for()
    page.keyboard.press("Shift+U")  # contacts.md is viewed, so going back wraps to the last file
    page.locator(".tab.selected", has_text="reconcile.py").wait_for()
    page.get_by_role("tab", name="Discussions (3 open)").wait_for()  # the key does nothing until discussions have loaded
    page.keyboard.press("d")
    page.locator(".tab.selected", has_text="PaymentService.java").wait_for()
    page.locator(".row-picked").first.wait_for()
    page.keyboard.press("d")
    page.locator(".tab.selected", has_text="reconcile.py").wait_for()
    page.keyboard.press("F1")
    page.get_by_role("combobox", name="Command").fill("unified")
    page.keyboard.press("Enter")
    page.locator(".pane[data-side=unified]").wait_for()
    page.keyboard.press("ControlOrMeta+Shift+p")
    page.get_by_role("combobox", name="Command").fill("dark")
    assert page.get_by_role("dialog", name="Commands").get_by_role("option").first.inner_text().startswith("Theme: dark")
    page.keyboard.press("Enter")
    from playwright.sync_api import expect
    expect(page.get_by_label("Theme")).to_have_value("dark")
    assert selected().startswith("reconcile.py")


def test_comment_templates(app, visit):
    page = visit(app)
    open_mr(page)
    open_file(page, "reconcile.py")
    number(page, "new", 11).click()
    page.get_by_label("Draft comment").fill("First.")
    page.locator(".inset").get_by_label("Insert a template").select_option(label="Edit templates…")
    page.get_by_role("button", name="Add a template").click()
    page.get_by_label("Template name").fill("Needs a test")
    assert page.get_by_role("button", name="Save").is_disabled()  # a name without text
    page.get_by_label("Template text").fill("Please add a test for this.")
    page.get_by_role("button", name="Save").click()
    page.locator(".inset").get_by_label("Insert a template").select_option(label="Needs a test")
    from playwright.sync_api import expect
    expect(page.get_by_label("Draft comment")).to_have_value("First.\n\nPlease add a test for this.")
    page.locator(".inset").get_by_role("button", name="Done").click()
    page.locator(".inset .draft", has_text="Please add a test for this.").wait_for()
    assert drafts(app) == [(11, "First.\n\nPlease add a test for this.")]
    page.reload()  # templates are kept
    open_file(page, "reconcile.py")
    page.locator(".inset").get_by_role("button", name="Edit").click()
    assert page.locator(".inset").get_by_label("Insert a template").locator("option").all_inner_texts() == ["Template…", "Needs a test", "Edit templates…"]


def test_add_and_test_an_ai_model(app, visit):
    from test_ai import KEY, Fake
    fake = Fake()
    try:
        page = visit(app)
        page.on("dialog", lambda d: d.accept())
        page.get_by_role("link", name="Settings").click()
        assert not page.get_by_role("button", name="Add a model").count()  # GitLab and models are separate pages
        page.get_by_role("tab", name="AI models").click()
        page.get_by_role("button", name="Add a model").click()
        page.get_by_label("Name").fill("Fast")
        page.get_by_label("Address").fill(fake.address + "/chat/completions")
        page.get_by_label("Model", exact=True).fill("model-a")
        page.get_by_label("API key").fill(KEY)
        assert page.get_by_label("Time limit in minutes").input_value() == "10" and not page.get_by_label("Turn off thinking").is_checked()  # the defaults
        page.get_by_label("Time limit in minutes").fill("25")
        assert page.get_by_label("Reviews at once").input_value() == "2" and page.get_by_text("Too many may slow the model service down or make it refuse requests.").count() == 1  # issue #38
        page.get_by_label("Reviews at once").fill("3")
        page.get_by_label("Turn off thinking").check()
        page.get_by_role("button", name="Save").click()
        row = page.locator(".models li", has_text="Fast")
        row.get_by_text("Key saved").wait_for()
        assert row.get_by_text(f"model-a at {fake.address}", exact=True).count() == 1 and row.get_by_text("Default").count() == 1
        assert row.get_by_text("Thinking off", exact=True).count() == 1 and row.get_by_text("Time limit: 25 minutes per request · 3 reviews at once", exact=True).count() == 1
        row.get_by_role("button", name="Test").click()
        row.get_by_text("as real-model-1: “Hello there”").wait_for()
        assert fake.requests[0][2]["chat_template_kwargs"] == {"enable_thinking": False}
        fake.mode = "key"
        row.get_by_role("button", name="Test").click()
        row.get_by_text("The model service did not accept the API key.").wait_for()
        assert KEY not in page.content() and [b["messages"][0]["content"] for _, _, b in fake.requests] == ["Reply with the single word: ready"] * 2
        row.get_by_role("button", name="Edit").click()
        assert page.get_by_label("Time limit in minutes").input_value() == "25" and page.get_by_label("Turn off thinking").is_checked() and page.get_by_label("Reviews at once").input_value() == "3"
        page.get_by_label("Reviews at once").fill("1")
        page.get_by_label("Turn off thinking").uncheck()
        page.get_by_label("Address").fill("ftp://nope")
        page.get_by_role("button", name="Save").click()
        page.get_by_text("Enter the full address, such as https://host/v1").wait_for()
        page.get_by_label("Address").fill("http://models.internal.example/v1")
        page.get_by_role("button", name="Save").click()
        row.get_by_text("model-a at http://models.internal.example/v1").wait_for()
        assert row.get_by_text("No key").count() == 1  # the key did not follow to the new address
        assert row.get_by_text("Thinking off").count() == 0 and row.get_by_text("Time limit: 25 minutes per request · 1 review at once", exact=True).count() == 1
        row.get_by_role("button", name="Remove").click()
        page.get_by_text("No models yet.").wait_for()
        page.get_by_role("tab", name="GitLab").click()
        page.get_by_text("no GitLab connection to set up").wait_for()
        page.get_by_role("link", name="Back to merge requests").click()
        page.get_by_role("button", name="Retry temporary card failures").first.wait_for()
        assert all("502" in x or "400" in x for x in page.problems) and len(page.problems) == 2  # the two failures asked for above
        page.problems.clear()
    finally:
        fake.close()


def test_ai_review_in_the_side_panel(app, visit):
    import json
    import re

    from test_ai import ANSWER, JAVA, KEY, Fake
    fake = Fake()
    try:
        page = visit(app)
        open_mr(page)
        page.get_by_role("tab", name="AI", exact=True).click()
        page.get_by_role("link", name="Settings").wait_for()  # no model yet
        with app.client() as c:
            c.put("/api/ai/models/Fast", json={"address": fake.address, "model": "model-a", "key": KEY})
        page.reload()
        page.get_by_role("tab", name="AI", exact=True).click()
        page.get_by_text(f"Sends the changed lines of this version to model-a at {fake.address}").wait_for()
        assert fake.requests == []  # opening the tab asks nothing
        fake.pieces = [json.dumps(ANSWER)]
        page.get_by_role("button", name="Review this version").click()
        page.get_by_text("Adds retries to payments.").wait_for()
        page.get_by_text("11 of 13 changed files were reviewed.").click()
        page.get_by_text("src/main/resources/logo.png: not reviewed. This is a binary file.").wait_for()
        assert page.locator(".finding").count() == 3 and page.get_by_text("rates.csv:1 cannot be matched to a line here").count() == 1
        page.get_by_role("button", name="PaymentService.java:18").click()  # jumps to the line
        page.get_by_role("tab", name="PaymentService.java", selected=True).wait_for()
        page.get_by_role("article", name="Retry is never null-checked").get_by_role("button", name="Make a draft").click()
        page.get_by_role("tab", name="My drafts (1)").wait_for()
        page.locator(".inset").get_by_text("retry can be null.").wait_for()  # the draft is beside the code, like one written by hand
        page.get_by_role("article", name="Far away").get_by_role("button", name="Dismiss").click()
        page.get_by_role("button", name="Show 2 handled").click()
        page.get_by_text("Far away — dismissed").wait_for()
        assert page.locator(".finding").count() == 1 and len(fake.requests) == 1 and {m for m, _ in app.service.demo.requests} <= {"GET"}
        assert JAVA in fake.requests[0][2]["messages"][1]["content"]
        fake.mode, fake.thoughts, fake.pieces = "thinking", ["Looking at the retry policy."], ['{"summary": ', '"Second.", "findings": []}']  # a second review is kept beside the first, and can be cancelled
        page.get_by_role("button", name="Review again").click()
        status = page.get_by_role("status")
        status.get_by_text(re.compile(r"^Reviewing part 1 of 1, thinking… 28 characters · \d s of 10 min · Fast \(model-a\)")).wait_for()  # issue #22: the model is working, for how long, and the limit
        page.wait_for_timeout(2100)
        assert re.search(r"thinking… 28 characters · [2-9] s of 10 min", status.inner_text())  # the time goes on while nothing arrives
        fake.mind.set()
        status.get_by_text("receiving the answer… 12 characters").wait_for()  # the same is said in the row of the running part (issue #38)
        page.get_by_role("button", name="Cancel").click()
        page.get_by_role("status").get_by_text("Cancelled ·").wait_for()
        which = page.get_by_role("combobox", name="Which review")
        which.select_option(index=1)
        page.get_by_text("Adds retries to payments.").wait_for()
        assert page.locator(".finding").count() == 1
    finally:
        fake.close()


def test_findings_are_grouped_by_file_and_easy_to_read(app, visit):
    """Issue #33: grouped by file in the order of the changes, High first; a severity that never wraps; styled inline code and code blocks wherever Markdown is shown."""
    import json

    from test_ai import JAVA, KEY, RATES, Fake
    retry, reconcile = JAVA.replace("PaymentService", "RetryPolicy"), "tools/reconcile.py"
    block = "```java\nString key = request.idempotencyKey();\nreturn gateway.charge(request.withKey(key));\n```"
    long = "`chargeWithRetry` repeats the call after `GatewayTimeoutException`.\n\n" + "\n\n".join(f"Paragraph {i} about the retry." for i in range(6)) + "\n\n" + block
    found = [("low", JAVA, 18, "Low on 18", "Short."), ("medium", reconcile, 10, "Medium in reconcile", "Keeps only `settled` rows."), ("medium", JAVA, 22, "Medium on 22", "Short."),
             ("high", JAVA, 20, "High on 20", long), ("medium", retry, 9, "Medium on 9", "Short."), ("medium", JAVA, 18, "Medium on 18", "Short."), ("high", retry, 3, "High on 3", "Short."),
             ("low", RATES, 1, "Not placed", "Short.")]
    fake = Fake()
    fake.pieces = [json.dumps({"summary": "Retries.", "findings": [{"path": p, "line": n, "severity": s, "category": "correctness", "title": t, "comment": c} for s, p, n, t, c in found]})]
    try:
        with app.client() as c:
            c.put("/api/ai/models/Fast", json={"address": fake.address, "model": "model-a", "key": KEY})
        page = visit(app, permissions=["clipboard-read", "clipboard-write"])
        open_mr(page)
        page.get_by_role("tab", name="AI", exact=True).click()
        page.get_by_role("button", name="Review this version").click()
        page.locator(".finding").nth(7).wait_for()
        groups = page.locator(".file-group")
        assert groups.locator("h3").all_inner_texts() == [f"{JAVA}\n4", f"{retry}\n2", f"{RATES}\n1", f"{reconcile}\n1"]  # in the order of the Changes tab
        assert page.locator(".finding-title").all_inner_texts() == ["High on 20", "Medium on 18", "Medium on 22", "Low on 18", "High on 3", "Medium on 9", "Not placed", "Medium in reconcile"]
        assert page.locator(".finding .sev").all_inner_texts() == ["High", "Medium", "Medium", "Low", "High", "Medium", "Low", "Medium"]
        unplaced = page.get_by_role("article", name="Not placed")
        assert unplaced.get_by_text("rates.csv:1 cannot be matched to a line here").count() == 1 and unplaced.locator(".spot").count() == 0
        one_line = "els => els.every(e => e.getBoundingClientRect().height < 1.5 * parseFloat(getComputedStyle(e).lineHeight))"
        assert page.locator(".finding .sev").evaluate_all(one_line)

        # a long text shows its first lines; its code block has a name and Copy
        card = page.get_by_role("article", name="High on 20")
        body = card.locator(".finding-body")
        short = body.bounding_box()["height"]
        assert short < 160 and card.get_by_role("button", name="Show more").count() == 1
        assert page.get_by_role("article", name="Low on 18").get_by_role("button", name="Show more").count() == 0
        card.get_by_role("button", name="Show more").click()
        card.get_by_role("button", name="Show less").wait_for()
        assert body.bounding_box()["height"] > short + 100
        card.locator(".code-head", has_text="java").wait_for()
        card.get_by_role("button", name="Copy the java code").click()
        card.locator(".code-head button", has_text="Copied").wait_for()
        assert page.evaluate("navigator.clipboard.readText()") == "String key = request.idempotencyKey();\nreturn gateway.charge(request.withKey(key));\n"
        card.get_by_role("button", name="Show less").click()
        card.get_by_role("button", name="Show more").wait_for()
        assert abs(body.bounding_box()["height"] - short) < 1

        def styled(code):  # inline code has its own background, unlike the text around it, in both themes
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                page.wait_for_timeout(100)
                mine, around = code.evaluate("e => [getComputedStyle(e).backgroundColor, getComputedStyle(e.closest('.card')).backgroundColor]")
                assert mine not in ("rgba(0, 0, 0, 0)", "transparent", around), (scheme, mine, around)
        styled(card.locator("p code").first)

        # narrow and wide, the severity stays on one line
        divider = page.get_by_role("separator", name="Resize review panel").bounding_box()
        page.mouse.move(divider["x"] + 2, divider["y"] + 300)
        page.mouse.down()
        page.mouse.move(divider["x"] + 1000, divider["y"] + 300, steps=5)
        page.mouse.up()
        page.wait_for_timeout(300)
        assert page.locator("aside.side[aria-label=Review]").bounding_box()["width"] < 250
        assert page.locator(".finding .sev").evaluate_all(one_line)
        spot = card.get_by_role("button", name="PaymentService.java:20")
        assert spot.get_attribute("title") == f"{JAVA}:20"
        spot.click()  # jumps to the line
        page.get_by_role("tab", name="PaymentService.java", selected=True).wait_for()
        page.locator(".pane[data-side=new] .row-picked").first.wait_for()

        # discussions and drafts show inline code the same way
        card.get_by_role("button", name="Make a draft").click()
        page.get_by_role("tab", name="My drafts (1)").click()
        styled(page.locator(".card.draft p code").first)
        page.get_by_role("tab", name="Discussions (3 open)").click()
        styled(page.locator(".thread", has_text="Good catch").locator("p code").first)
        assert {m for m, _ in app.service.demo.requests} <= {"GET"}
    finally:
        fake.close()


def test_chat_with_the_model_about_selected_code(app, visit):
    """Issue #32: select code, ask, see what is attached and remove or add it, stream an answer, make a draft of it, and keep the conversation."""
    import re

    from playwright.sync_api import expect
    from test_ai import KEY, Fake
    fake = Fake()
    try:
        with app.client() as c:
            c.put("/api/ai/models/Fast", json={"address": fake.address, "model": "model-a", "key": KEY})
        page = visit(app, permissions=["clipboard-read", "clipboard-write"])
        open_mr(page)
        open_file(page, "PaymentService.java")
        page.get_by_role("tab", name="Chat").click()
        page.get_by_text("What would you like to know?").wait_for()
        page.get_by_role("button", name="What could break here?").click()  # a suggestion fills the composer, and sends nothing
        box = page.get_by_label("Ask about this merge request")
        expect(box).to_have_value("What could break here?")
        page.get_by_role("tab", name="Discussions (3 open)").click()
        select(page, "new", "private final RetryPolicy retry", "private final Sleeper sleeper")
        page.keyboard.press("a")  # asks about the selected lines: the Chat tab opens with them attached
        chips = page.get_by_role("list", name="Attached")
        chips.get_by_text("PaymentService.java:18–19").wait_for()
        expect(box).to_have_value("What could break here?")  # what was written is kept
        page.get_by_role("button", name="Remove PaymentService.java:18–19").click()
        expect(chips).to_have_count(0)
        select(page, "new", "private final RetryPolicy retry", "private final Sleeper sleeper")
        page.get_by_role("button", name="Ask AI").click()
        chips.get_by_text("PaymentService.java:18–19").wait_for()
        page.get_by_role("button", name="Attach").click()
        page.get_by_role("menuitem", name="Changes to PaymentService.java").click()
        chips.get_by_text("Changes to PaymentService.java").wait_for()
        page.get_by_role("button", name="Remove Changes to PaymentService.java").click()
        assert fake.requests == []  # attaching asks nothing
        fake.mode, fake.thoughts = "thinking", ["Two new fields."]
        fake.pieces = ["Both fields ", "can be null:\n\n```java\nObjects.requireNonNull(retry);\n```\n"]
        box.press("Enter")
        status = page.get_by_role("status").filter(has_text="thinking")
        status.get_by_text(re.compile(r"^thinking… 15 characters · \d s of 10 min · Fast$")).wait_for()
        assert page.get_by_role("button", name="Stop").count() == 1
        fake.mind.set()
        fake.go.set()
        answer = page.get_by_role("article", name="Answer")
        answer.locator(".code-head", has_text="java").wait_for()
        assert answer.locator("strong, code").first.count() and answer.locator("script, img, iframe").count() == 0
        answer.get_by_role("button", name="Copy the java code").click()
        answer.locator(".code-head button", has_text="Copied").wait_for()
        assert page.evaluate("navigator.clipboard.readText()") == "Objects.requireNonNull(retry);\n"
        assert page.get_by_role("button", name="Send", exact=True).count() == 1
        system, user = fake.requests[0][2]["messages"]  # exactly what was shown
        assert user["content"] == "Attachment 1: src/main/java/com/acme/checkout/payment/PaymentService.java, lines 18–19 of the new version\n```\n    private final RetryPolicy retry;\n    private final Sleeper sleeper;\n```\n\nWhat could break here?"
        page.locator(".ask summary", has_text="PaymentService.java:18–19").click()  # the history shows what was sent
        page.locator(".ask pre", has_text="private final Sleeper sleeper;").wait_for()
        assert page.get_by_role("tab", name="My drafts (0)").count() == 1
        answer.get_by_role("button", name="Draft on PaymentService.java:19").click()
        page.get_by_role("tab", name="My drafts (1)", selected=True).wait_for()
        page.locator(".inset .draft", has_text="Both fields can be null").wait_for()  # beside the code, like a draft written by hand
        assert [(d["end_line"], d["body"]) for d in app.service.drafts(1)] == [(19, "".join(fake.pieces))]

        # the conversation is kept; another can be started, switched to and deleted
        page.reload()
        page.get_by_role("tab", name="Chat").click()
        page.get_by_role("article", name="Answer").locator(".code-head").wait_for()
        page.get_by_role("button", name="New chat").click()
        fake.mode, fake.thoughts, fake.pieces = "ok", [], ["It retries."]
        box.fill("Explain this pattern")
        page.get_by_role("button", name="Send", exact=True).click()
        page.get_by_role("article", name="Answer").get_by_text("It retries.").wait_for()
        conversation = page.get_by_label("Conversation")
        assert conversation.locator("option").all_inner_texts() == ["Explain this pattern", "What could break here?"]
        conversation.select_option(label="What could break here?")
        page.get_by_role("article", name="Answer").get_by_text("Both fields can be null:").wait_for()
        page.on("dialog", lambda d: d.accept())
        page.get_by_role("button", name="Delete this chat").click()
        page.get_by_role("article", name="Answer").get_by_text("It retries.").wait_for()
        expect(conversation.locator("option")).to_have_count(1)
        page.get_by_role("tab", name="Discussions (3 open)").click()  # a discussion can be asked about too
        page.get_by_role("complementary", name="Review").get_by_role("button", name="Ask about this").first.click()
        page.get_by_role("tab", name="Chat", selected=True).wait_for()
        page.get_by_role("button", name="Remove Discussion by Mina Okafor").click()

        # dark and light, and a narrow panel
        bubble = page.locator(".bubble").first
        light = bubble.evaluate("e => getComputedStyle(e).backgroundColor")
        page.emulate_media(color_scheme="dark")
        page.wait_for_function("([e, c]) => getComputedStyle(e).backgroundColor !== c", arg=[bubble.element_handle(), light])
        divider = page.get_by_role("separator", name="Resize review panel").bounding_box()
        page.mouse.move(divider["x"] + 2, divider["y"] + 300)
        page.mouse.down()
        page.mouse.move(divider["x"] + 1000, divider["y"] + 300, steps=5)
        page.mouse.up()
        page.wait_for_timeout(300)
        panel, pill, send = (page.locator(x).bounding_box() for x in ("aside.side[aria-label=Review]", ".pill", ".pill .send"))
        assert panel["width"] < 250 and pill["x"] >= panel["x"] and send["x"] + send["width"] <= panel["x"] + panel["width"]
        box.fill("Short?")
        page.get_by_role("button", name="Send", exact=True).click()
        page.get_by_role("article", name="Answer").last.get_by_text("It retries.").wait_for()
        assert {m for m, _ in app.service.demo.requests} == {"GET"}  # nothing was written to GitLab
    finally:
        fake.close()


def test_chat_attachments_are_kept_per_version_and_told_apart_by_what_they_name(app, visit):
    """Codex review of #34: two discussions with one label are both attached, and an attachment read from one version is never offered with another."""
    from playwright.sync_api import expect
    note = dict(author={"id": 99, "name": "You", "username": "you"}, created_at="2025-12-04T10:00:00Z", updated_at="2025-12-04T10:00:00Z", system=False, resolved=False, resolvable=True, position=None)
    app.service.demo.made += [dict(id=f"{i}" * 40, individual_note=False, notes=[note | dict(id=900 + i, body=body)]) for i, body in ((7, "First general note."), (8, "Second general note."))]
    with app.client() as c:  # a model is needed to show the composer; nothing is asked
        c.put("/api/ai/models/Fast", json={"address": "https://model.invalid/v1", "model": "model-a", "key": "k" * 20})
    page = visit(app)
    open_mr(page)
    panel = page.get_by_role("complementary", name="Review")
    for body in ("First general note.", "Second general note."):
        page.get_by_role("tab", name="Discussions (5 open)").click()
        panel.locator("article", has_text=body).get_by_role("button", name="Ask about this").click()
        page.get_by_role("tab", name="Chat", selected=True).wait_for()
    chips = page.get_by_role("list", name="Attached").get_by_role("listitem")
    expect(chips).to_have_text(["Discussion by You✕", "Discussion by You✕"])  # one label, two discussions: both are kept
    open_file(page, "PaymentService.java")
    select(page, "new", "private final RetryPolicy retry", "private final Sleeper sleeper")
    page.get_by_role("button", name="Ask AI").click()
    page.get_by_role("button", name="Ask AI").click()  # the same lines again replace the chip
    expect(chips).to_have_count(3)
    app.service.demo.v2 = True
    page.get_by_role("button", name="Refresh").click()
    page.get_by_role("button", name="Open version 2").click()
    page.get_by_text("0 of 14 viewed").wait_for()
    page.get_by_role("tab", name="Chat").click()
    page.get_by_text("What would you like to know?").wait_for()
    expect(chips).to_have_count(0)  # read from version 1, so not offered with version 2
    page.get_by_label("Version", exact=True).select_option(label="Version 1 (8f95875f)")
    page.get_by_role("tab", name="Chat").click()
    expect(chips).to_have_count(3)  # still there when version 1 is open again


def test_a_chat_selection_ends_where_it_was_selected_and_a_question_too_large_to_send_is_refused(app, visit):
    """Codex review of #34: a unified selection ending on a removed line is numbered on the old side; selected lines over the 1 MB request limit are refused before sending."""
    from playwright.sync_api import expect
    with app.client() as c:  # a model is needed to show the composer; nothing is asked
        c.put("/api/ai/models/Fast", json={"address": "https://model.invalid/v1", "model": "model-a", "key": "k" * 20})
    page = visit(app)
    open_mr(page)
    open_file(page, "PaymentService.java")
    page.get_by_role("radio", name="Unified").click()
    page.locator(".pane[data-side=unified]").wait_for()
    page.wait_for_timeout(300)
    select(page, "unified", "private final RetryPolicy retry", "Clock clock) {")
    page.get_by_role("button", name="Ask AI").click()
    chips = page.get_by_role("list", name="Attached")
    chips.get_by_text("PaymentService.java:18–19 (old version)").wait_for()  # it ends on the removed line 19
    page.locator(".chip", has_text="(old version)").hover()
    assert page.locator(".chip", has_text="(old version)").get_attribute("title").startswith("src/main/java/com/acme/checkout/payment/PaymentService.java, lines 18–19 of the old version")
    big = {"kind": "selection", "path": "big.txt", "side": "new", "start": 1, "end": 2, "commit": None, "text": "x" * 1_100_000, "label": "big.txt:1–2", "about": "big.txt", "chars": 1_100_000, "sha": "0" * 64}
    page.route("**/chat-attachment", lambda route: route.fulfill(json=big))  # selected lines larger than any the demo has
    page.get_by_role("button", name="Ask AI").click()
    chips.get_by_text("big.txt:1–2").wait_for()
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "/chats" in r.url and r.method == "POST" else None)
    box = page.get_by_label("Ask about this merge request")
    box.fill("Why?")
    box.press("Enter")
    expect(page.get_by_role("complementary", name="Review").get_by_role("alert")).to_contain_text("The selected lines attached are too large to send together: 1.0 MB, and at most 1 MB can be sent in one question.")
    assert sent == [] and app.service.db.all("SELECT * FROM chat") == []
    expect(box).to_have_value("Why?")  # nothing written is lost


def test_what_is_written_while_a_question_is_being_sent_is_kept(app, visit):
    """Codex review of #34: only the question that was sent and its attachments leave the composer when the server takes it."""
    import threading

    from playwright.sync_api import expect
    from test_ai import KEY, Fake
    fake, taken, ask = Fake(), threading.Event(), app.service.ask_chat
    app.service.ask_chat = lambda *a, **k: (taken.wait(10), ask(*a, **k))[1]  # the server takes its time to accept the question
    try:
        with app.client() as c:
            c.put("/api/ai/models/Fast", json={"address": fake.address, "model": "model-a", "key": KEY})
        page = visit(app)
        open_mr(page)
        open_file(page, "PaymentService.java")
        page.get_by_role("tab", name="Chat").click()
        box = page.get_by_label("Ask about this merge request")
        box.fill("First question")
        box.press("Enter")
        box.fill("Second question")  # while the first is being sent
        select(page, "new", "private final RetryPolicy retry", "private final Sleeper sleeper")
        page.get_by_role("button", name="Ask AI").click()
        page.get_by_role("list", name="Attached").get_by_text("PaymentService.java:18–19").wait_for()
        taken.set()
        page.get_by_role("article", name="Answer").get_by_text("Hello there").wait_for()
        expect(box).to_have_value("Second question")
        expect(page.get_by_role("list", name="Attached").get_by_role("listitem")).to_have_text(["PaymentService.java:18–19✕"])
        assert fake.requests[0][2]["messages"][1]["content"] == "First question"
    finally:
        app.service.ask_chat = ask
        fake.close()


def test_chat_steps_are_shown_as_they_happen_and_after_a_reload(app, visit):
    """Issue #36: what the model reads by itself is a line per step between the question and the answer, live and after a reload, in both themes;
    a read opens that file at that line."""
    import threading

    from playwright.sync_api import expect
    from test_ai import JAVA, KEY, Fake
    fake = Fake()
    try:
        with app.client() as c:
            c.put("/api/ai/models/Fast", json={"address": fake.address, "model": "model-a", "key": KEY})
        page = visit(app)
        open_mr(page)
        page.get_by_role("tab", name="Chat").click()
        fake.calls, fake.modes, fake.go = [[("read_file", {"path": JAVA, "start_line": 20, "end_line": 30}), ("search", {"text": "RetryPolicy"})], [("read_file", {"path": "../secret"})]], ["ok", "ok", "slow"], threading.Event()
        fake.pieces = ["It retries ", "on timeouts."]
        box = page.get_by_label("Ask about this merge request")
        box.fill("How does it retry?")
        box.press("Enter")
        steps = page.get_by_role("list", name="Steps").get_by_role("listitem")
        expect(steps).to_have_text([f"Read {JAVA} (lines 20–30 of 73)", 'Searched "RetryPolicy" — 4 matches', "Refused to read ../secret: Paths cannot contain '..': only files inside the repository can be read."])
        assert page.get_by_role("button", name="Stop").count() == 1  # still answering: the steps came first
        fake.go.set()
        page.get_by_role("article", name="Answer").get_by_text("It retries on timeouts.").wait_for()
        error = page.locator(".steps .error").evaluate("e => getComputedStyle(e).color")
        assert error != page.locator(".steps li").first.evaluate("e => getComputedStyle(e).color")
        page.reload()
        page.get_by_role("tab", name="Chat").click()
        expect(steps).to_have_count(3)  # kept with the answer
        light = steps.first.evaluate("e => getComputedStyle(e).color")
        page.emulate_media(color_scheme="dark")
        page.wait_for_function("([e, c]) => getComputedStyle(e).color !== c", arg=[steps.first.element_handle(), light])
        steps.first.get_by_role("button").click()  # a read opens that file at that line
        page.locator(".tab.selected", has_text="PaymentService.java file").wait_for()
        page.locator(".pane[data-side=file] .row-picked").wait_for()
        assert steps.nth(1).get_by_role("button").count() == 0 and {m for m, _ in app.service.demo.requests} == {"GET"}
    finally:
        fake.close()


def test_parts_of_a_review_and_the_list_of_reviews_running_and_waiting(app, visit, monkeypatch):
    """Issue #38: every part of a review with its files, state and time; and from any page the reviews running and waiting, with a link to each and Cancel."""
    import re

    from playwright.sync_api import expect
    from test_ai import EMPTY, KEY, Fake, until

    from review_workbench import review
    monkeypatch.setitem(review.PROFILES, "quick", review.Profile("quick", "diff-1", 2500, 8, 1000))  # small requests, so the demo change has several parts
    fake = Fake()
    fake.pieces, fake.modes, fake.mode = EMPTY, ["held", "down"], "held"  # every answer waits to be let go; the second part fails
    try:
        with app.client() as c:
            c.put("/api/ai/models/Fast", json={"address": fake.address, "model": "model-a", "key": KEY, "reviews_at_once": 1})
            other = c.post("/api/open", json={"project": PROJECT, "iid": 43}).json()["revision"]
        page = visit(app)
        indicator = page.get_by_role("button", name=re.compile("^Reviews: "))
        assert indicator.count() == 0  # nothing runs: nothing is shown
        open_mr(page)
        page.get_by_role("tab", name="AI", exact=True).click()
        page.get_by_role("button", name="Review this version").click()
        until(lambda: fake.holding() == 1)

        # while running, the list is open: the running part with what it is doing, its time and the limit, the others waiting
        parts = page.get_by_role("list", name="Parts").locator("> li")
        parts.first.locator(".state", has_text="Running").wait_for()
        n = parts.count()
        assert n >= 3 and page.locator("details.parts").get_attribute("open") is not None
        assert page.locator(".parts > summary").inner_text() == f"{n} parts: 1 running, {n - 1} waiting"
        assert re.fullmatch(r"1\s+\d+ files?\s+Running\s+\d+ s\s+waiting for the model… · 10 min limit", parts.first.inner_text().strip())
        assert re.fullmatch(r"2\s+\d+ files?\s+Waiting", parts.nth(1).inner_text().strip())
        page.get_by_role("status").get_by_text(re.compile(rf"^Reviewing part 1 of {n}, waiting for the model… · \d+ s of 10 min")).wait_for()  # the line above it is as before
        files = parts.first.locator(".files")
        assert "docs/operations/payments-runbook.md" in files.get_attribute("title").split("\n")  # the names on hover, and when opened
        files.click()
        parts.first.locator("ul li", has_text="docs/operations/payments-runbook.md").wait_for()
        files.click()
        indicator.get_by_text("1 running", exact=True).wait_for()  # the top bar says so by itself

        # a second merge request is reviewed with the same model, which takes one at once: it waits
        with app.client() as c:
            waiting = c.post(f"/api/revisions/{other}/ai/runs", json={"name": "Fast"}).json()["id"]
        indicator.get_by_text("1 running · 1 waiting", exact=True).wait_for(timeout=15000)
        indicator.click()
        listed = page.get_by_role("dialog", name="Reviews running and waiting")
        rows = listed.locator("li")
        assert rows.count() == 2
        assert re.fullmatch(rf"Retry temporary card failures\s+Cancel\s+{PROJECT} !42 · Version 1 \([0-9a-f]{{8}}\) · Fast\s+Running · part 1 of {n} · asked (just now|1 min ago)", rows.nth(0).inner_text().strip())
        assert re.fullmatch(rf"Document the ledger client\s+Cancel\s+{PROJECT} !43 · Version 1 \([0-9a-f]{{8}}\) · Fast\s+Waiting · 1st in line for Fast · asked (just now|1 min ago)", rows.nth(1).inner_text().strip())
        for scheme in ("light", "dark"):  # readable in both themes
            page.emulate_media(color_scheme=scheme)
            page.wait_for_timeout(100)
            ink, paper = rows.nth(0).locator("a").evaluate("e => [getComputedStyle(e).color, getComputedStyle(e.closest('dialog')).backgroundColor]")
            assert ink != paper and paper not in ("rgba(0, 0, 0, 0)", "transparent"), (scheme, ink, paper)
        fake.release()  # part 1 is answered, part 2 fails, part 3 is held: the open list follows by itself
        rows.nth(0).get_by_text(f"Running · part 3 of {n}").wait_for()
        assert fake.holding() == 1 and len(fake.requests) == 3

        # the link opens that merge request's AI tab; Cancel in the list ends the waiting review
        rows.nth(1).get_by_role("link", name="Document the ledger client").click()
        page.get_by_role("status").get_by_text(re.compile(r"^Waiting… · Fast \(model-a\)")).wait_for()
        assert page.url.endswith(f"#/r/{other}/ai") and listed.count() == 0 and page.get_by_role("tab", name="AI", exact=True).get_attribute("aria-selected") == "true"
        assert page.locator("details.parts").count() == 0  # it has no parts yet
        page.keyboard.press("F1")  # the list is also a command
        page.get_by_role("combobox", name="Command").fill("reviews running")
        page.keyboard.press("Enter")
        listed.get_by_role("button", name="Cancel the review of Document the ledger client").click()
        expect(rows).to_have_count(1)
        listed.get_by_role("button", name="Close").click()
        page.get_by_role("status").get_by_text("Cancelled ·").wait_for()
        with app.client() as c:
            assert c.get(f"/api/ai/runs/{waiting}").json()["status"] == "CANCELLED"
        indicator.get_by_text("1 running", exact=True).click()
        rows.nth(0).get_by_role("link", name="Retry temporary card failures").click()
        page.get_by_role("status").get_by_text(re.compile(rf"^Reviewing part 3 of {n}")).wait_for()

        # the failed part shows its error; a narrow panel still shows every row whole
        failed = parts.nth(1)
        assert re.fullmatch(r"2\s+\d+ files?\s+Failed\s+(<1|\d+) s\s+The model service failed. It said: overloaded", failed.inner_text().strip())
        assert re.fullmatch(r"1\s+\d+ files?\s+Done\s+(<1|\d+) s", parts.first.inner_text().strip())
        for scheme in ("light", "dark"):
            page.emulate_media(color_scheme=scheme)
            page.wait_for_timeout(100)
            colours = page.locator(".parts .state").evaluate_all("els => els.slice(0, 3).map(e => getComputedStyle(e).color)")
            assert len(set(colours)) == 3, (scheme, colours)  # done, failed and running are told apart
        divider = page.get_by_role("separator", name="Resize review panel").bounding_box()
        page.mouse.move(divider["x"] + 2, divider["y"] + 300)
        page.mouse.down()
        page.mouse.move(divider["x"] + 1000, divider["y"] + 300, steps=5)
        page.mouse.up()
        page.wait_for_timeout(300)
        assert page.locator("aside.side[aria-label=Review]").bounding_box()["width"] < 250
        assert page.get_by_role("list", name="Parts").evaluate("e => e.scrollWidth <= e.clientWidth && [...e.querySelectorAll('summary > span')].every(s => s.getBoundingClientRect().height < 24)")

        # once finished the list is folded, so that the findings stay on top; it opens again
        for _ in range(n - 2):
            until(lambda: fake.holding() == 1)
            fake.release()
        page.get_by_role("status").get_by_text("Partly completed ·").wait_for()
        expect(page.locator("details.parts")).not_to_have_attribute("open", "")
        assert page.locator(".parts > summary").inner_text() == f"{n} parts: {n - 1} done, 1 failed" and not parts.first.is_visible()
        expect(indicator).to_have_count(0)  # nothing runs any more
        page.locator(".parts > summary").click()
        failed.get_by_text("It said: overloaded").wait_for()
        assert parts.locator(".state").all_inner_texts() == ["Done", "Failed", *["Done"] * (n - 2)] and len(fake.requests) == n

        # from the merge request list and from Settings too
        with app.client() as c:
            again = c.post(f"/api/revisions/{other}/ai/runs", json={"name": "Fast"}).json()["id"]
        until(lambda: fake.holding() == 1)
        page.get_by_role("link", name="Back to merge requests").click()
        indicator.get_by_text("1 running", exact=True).wait_for()
        page.get_by_role("link", name="Settings").click()
        indicator.get_by_text("1 running", exact=True).click()
        rows.nth(0).get_by_text("Running · part 1 of 1").wait_for()
        rows.nth(0).get_by_role("link", name="Document the ledger client").click()
        page.get_by_role("status").get_by_text(re.compile(r"^Reviewing part 1 of 1, waiting for the model…")).wait_for()  # opened on the AI tab straight away; regression: it showed the review this page had seen last, not the one asked for elsewhere
        indicator.click()
        listed.get_by_role("button", name="Cancel the review of Document the ledger client").click()
        listed.get_by_text("No review is running or waiting.").wait_for()
        listed.get_by_role("button", name="Close").click()
        page.get_by_role("status").get_by_text("Cancelled ·").wait_for()
        expect(indicator).to_have_count(0)
        with app.client() as c:
            assert c.get(f"/api/ai/runs/{again}").json()["status"] == "CANCELLED"
        assert {m for m, _ in app.service.demo.requests} <= {"GET"}
    finally:
        fake.close()
