"""Command-line interface for new-quarter."""

import typer

app = typer.Typer(
    help="Archive last quarter's class folders and set up this quarter's."
)


@app.command()
def status() -> None:
    """Show the class folders for the current quarter."""
    typer.echo("Nothing here yet.")


def main() -> None:
    app()
