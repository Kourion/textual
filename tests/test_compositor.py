from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal
from textual.geometry import Region
from textual.strip import Strip
from textual.widgets import Static


async def test_compositor_scroll_placements():
    """Regression test for https://github.com/Textualize/textual/issues/5249
    The Static should remain visible.
    """

    class ScrollApp(App):
        CSS = """
        Screen {
            overflow: scroll;
        }
        Container {
            width: 200vw;
        }
        #hello {
            width: 20;
            height: 10;
            offset: 50 10;
            background: blue;
            color: white;
        }
        """

        def compose(self) -> ComposeResult:
            with Container():
                yield Static("Hello", id="hello")

        def on_mount(self) -> None:
            self.screen.scroll_to(20, 0, animate=False)

    app = ScrollApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        static = app.query_one("#hello")
        widgets = app.screen._compositor.visible_widgets
        # The static wasn't scrolled out of view, and should be visible
        # This wasn't the case <= v0.86.1
        assert static in widgets


WIDE_TEXT = "4ヶ月間の平均です"


class OverlayWideCharactersApp(App):
    """An overlay with double-width characters, over two widgets.

    The boundary between the two widgets below (x=4) falls in the middle of "月".
    """

    CSS = """
    Screen { layers: base overlay; }
    Horizontal { height: 3; }
    #left { width: 4; height: 3; background: red; }
    #right { width: 1fr; height: 3; background: blue; }
    #overlay { layer: overlay; offset: 0 1; width: auto; height: 1; }
    """

    def compose(self) -> ComposeResult:
        with Horizontal():
            yield Static(id="left")
            yield Static(id="right")
        yield Static(WIDE_TEXT, id="overlay")


async def test_overlay_does_not_split_double_width_characters():
    """Regression test for https://github.com/Textualize/textual/issues/5655

    A widget edge underneath an overlay (such as a Tooltip or a Select's list)
    could split a double-width character in the overlay, which was then rendered
    as blank cells.
    """
    app = OverlayWideCharactersApp()
    async with app.run_test(size=(40, 5)) as pilot:
        await pilot.pause()
        compositor = app.screen._compositor

        # Full update
        strips = compositor.render_strips()
        assert strips[1].text.startswith(WIDE_TEXT)
        assert strips[1].cell_length == 40

        # Partial updates, including one that starts in the middle of the merged chop
        for dirty_region in (Region(0, 1, 40, 1), Region(4, 1, 10, 1)):
            compositor._dirty_regions.add(dirty_region)
            update = compositor.render_partial_update()
            assert update is not None
            line = Strip.join(update.chops[1].values())
            assert line.text.startswith(WIDE_TEXT)
            assert line.cell_length == 40
            assert "月" in update.render_segments(app.console)


async def test_double_width_character_still_split_by_widget_above():
    """If a widget above covers half of a double-width character, it must still be split."""

    class CoverApp(OverlayWideCharactersApp):
        CSS = (
            OverlayWideCharactersApp.CSS
            + """
        #cover { layer: overlay; width: 2; height: 1; offset: 4 0; background: green; }
        """
        )

        def compose(self) -> ComposeResult:
            yield from super().compose()
            yield Static(id="cover")

    app = CoverApp()
    async with app.run_test(size=(40, 5)) as pilot:
        await pilot.pause()
        line = app.screen._compositor.render_strips()[1]
        assert line.cell_length == 40
        # "月" (cells 3-4) is half covered, so it is blank; the rest is intact
        assert line.text.startswith("4ヶ ")
        assert "の平均です" in line.text


async def test_overlay_over_several_hidden_edges():
    """Neighbouring hidden edges that both split double-width characters are merged in to one chop."""

    class SeveralEdgesApp(OverlayWideCharactersApp):
        CSS = """
        Screen { layers: base overlay; }
        Horizontal { height: 3; }
        #left { width: 4; height: 3; }
        #middle { width: 2; height: 3; }
        #right { width: 1fr; height: 3; }
        #overlay { layer: overlay; offset: 0 1; width: auto; height: 1; }
        """

        def compose(self) -> ComposeResult:
            # Edges at x=4 (inside "月") and x=6 (inside "間")
            with Horizontal():
                yield Static(id="left")
                yield Static(id="middle")
                yield Static(id="right")
            yield Static(WIDE_TEXT, id="overlay")

    app = SeveralEdgesApp()
    async with app.run_test(size=(40, 5)) as pilot:
        await pilot.pause()
        compositor = app.screen._compositor
        assert compositor.render_strips()[1].text.startswith(WIDE_TEXT)

        compositor._dirty_regions.add(Region(0, 1, 40, 1))
        update = compositor.render_partial_update()
        assert update is not None
        chops_line = update.chops[1]
        assert chops_line[0].text == WIDE_TEXT
        # The chops that were merged in are empty
        assert not chops_line[4] and not chops_line[6]
        output = update.render_segments(app.console)
        assert "月" in output and "間" in output


async def test_refresh_widget_under_either_half_of_double_width_character():
    """Refreshing the widget under either half of a double-width character keeps it whole.

    Such as a hover style changing on a widget under a Tooltip.
    """
    app = OverlayWideCharactersApp()
    async with app.run_test(size=(40, 5)) as pilot:
        await pilot.pause()
        compositor = app.screen._compositor
        for widget_id in ("#left", "#right"):
            compositor._dirty_regions.add(app.query_one(widget_id).region)
            update = compositor.render_partial_update()
            assert update is not None
            assert "月" in update.render_segments(app.console), widget_id


async def test_partial_update_ending_inside_double_width_character():
    """A partial update that ends in the middle of a double-width character writes all of it."""

    class WideTextApp(App):
        def compose(self) -> ComposeResult:
            yield Static(WIDE_TEXT)

    app = WideTextApp()
    async with app.run_test(size=(40, 5)) as pilot:
        await pilot.pause()
        compositor = app.screen._compositor
        # Ends at x=4, between the two halves of "月"
        compositor._dirty_regions.add(Region(0, 0, 4, 1))
        update = compositor.render_partial_update()
        assert update is not None
        assert "4ヶ月" in update.render_segments(app.console)
