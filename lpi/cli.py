"""Typer CLI entrypoint for Label Padhega India (`lpi`)."""

from __future__ import annotations

from pathlib import Path

import typer

from lpi import __version__
from lpi.render.font_torture import render_font_torture_png

app = typer.Typer(
    name="lpi",
    help="Label Padhega India: Visual Task Factory CLI.",
    no_args_is_help=True,
)


@app.command()
def version() -> None:
    """Print the installed LPI version."""
    typer.echo(f"lpi {__version__}")


@app.command("render-font-torture")
def render_font_torture(
    out: Path = typer.Option(
        Path("reports/font_torture.png"),
        "--out",
        help="Output PNG path for the font torture sheet.",
    ),
) -> None:
    """Render the Indic + rupee font torture page via Playwright Chromium."""
    png_path, dom_text = render_font_torture_png(out)
    typer.echo(f"Rendered {png_path} ({len(dom_text)} chars in DOM)")


if __name__ == "__main__":
    app()
