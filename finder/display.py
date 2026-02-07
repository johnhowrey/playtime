"""Display and output formatting for open house results."""

import html
import logging
from datetime import datetime

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .models import OpenHouse

logger = logging.getLogger(__name__)
console = Console()


def display_results(listings: list[OpenHouse], config: dict) -> None:
    """Display open house listings in a formatted table."""
    if not listings:
        console.print("\n[yellow]No open houses found matching your criteria.[/yellow]\n")
        return

    output = config.get("output", {})
    sort_by = output.get("sort_by", "date")
    sort_order = output.get("sort_order", "asc")
    reverse = sort_order == "desc"

    # Sort listings
    sort_keys = {
        "price": lambda x: x.price or 0,
        "date": lambda x: x.open_house_start or datetime.max,
        "sqft": lambda x: x.sqft or 0,
        "beds": lambda x: x.beds or 0,
    }
    key_fn = sort_keys.get(sort_by, sort_keys["date"])
    listings.sort(key=key_fn, reverse=reverse)

    # Build table
    table = Table(
        title=f"Open Houses ({len(listings)} found)",
        show_lines=True,
        title_style="bold cyan",
        border_style="dim",
    )

    table.add_column("#", style="dim", width=3, justify="right")
    table.add_column("Address", style="white", min_width=30)
    table.add_column("Price", style="green", justify="right")
    table.add_column("Beds/Baths", justify="center")
    table.add_column("SqFt", justify="right")
    table.add_column("Open House", style="cyan", min_width=25)
    table.add_column("Source", style="dim")

    for i, listing in enumerate(listings, 1):
        table.add_row(
            str(i),
            listing.full_address,
            listing.price_display,
            listing.beds_baths_display,
            listing.sqft_display,
            listing.open_house_display,
            listing.source,
        )

    console.print()
    console.print(table)
    console.print()

    # Save HTML if configured
    if output.get("save_html", False):
        html_file = output.get("html_file", "open_houses.html")
        save_html_report(listings, html_file, config)
        console.print(f"[dim]HTML report saved to: {html_file}[/dim]\n")


def display_tour_schedule(
    schedule: list[dict], total_drive_minutes: float, config: dict
) -> None:
    """Display the optimized tour schedule."""
    if not schedule:
        console.print("\n[yellow]No tour schedule to display.[/yellow]\n")
        return

    console.print()
    console.print(
        Panel(
            f"[bold]Optimized Open House Tour[/bold]\n"
            f"[dim]{len(schedule)} stops | "
            f"~{int(total_drive_minutes)} min total driving[/dim]",
            border_style="cyan",
        )
    )

    table = Table(show_lines=True, border_style="dim")
    table.add_column("Stop", style="bold cyan", width=4, justify="right")
    table.add_column("Arrive By", style="green", min_width=12)
    table.add_column("Open House Window", style="yellow", min_width=22)
    table.add_column("Address", min_width=30)
    table.add_column("Price", style="green", justify="right")
    table.add_column("Details", min_width=15)
    table.add_column("Drive", style="dim", justify="right")

    for entry in schedule:
        listing = entry["listing"]
        stop_num = entry["stop"]
        arrive_by = entry.get("arrive_by", "")
        drive_from_prev = entry.get("drive_minutes", 0)

        drive_text = f"{int(drive_from_prev)} min" if stop_num > 1 else "Start"

        table.add_row(
            str(stop_num),
            arrive_by,
            listing.open_house_display,
            listing.full_address,
            listing.price_display,
            f"{listing.beds_baths_display} | {listing.sqft_display}",
            drive_text,
        )

    console.print(table)

    # Print navigation link
    if schedule:
        addresses = [entry["listing"].full_address for entry in schedule]
        maps_url = _build_google_maps_url(addresses)
        console.print(f"\n[bold]Google Maps route:[/bold] {maps_url}\n")

    # Save HTML if configured
    output = config.get("output", {})
    if output.get("save_html", False):
        html_file = output.get("html_file", "open_houses.html")
        save_html_tour(schedule, total_drive_minutes, html_file, config)
        console.print(f"[dim]HTML report saved to: {html_file}[/dim]\n")


def _build_google_maps_url(addresses: list[str]) -> str:
    """Build a Google Maps directions URL for a list of addresses."""
    from urllib.parse import quote

    if not addresses:
        return ""
    if len(addresses) == 1:
        return f"https://www.google.com/maps/search/?api=1&query={quote(addresses[0])}"

    origin = quote(addresses[0])
    destination = quote(addresses[-1])
    waypoints = "|".join(quote(a) for a in addresses[1:-1])

    url = (
        f"https://www.google.com/maps/dir/?api=1"
        f"&origin={origin}"
        f"&destination={destination}"
    )
    if waypoints:
        url += f"&waypoints={waypoints}"

    return url


def save_html_report(listings: list[OpenHouse], filepath: str, config: dict) -> None:
    """Save results to an HTML file."""
    search = config.get("search", {})
    location = search.get("location", "Unknown")

    rows = ""
    for i, listing in enumerate(listings, 1):
        link = (
            f'<a href="{html.escape(listing.listing_url)}" target="_blank">View</a>'
            if listing.listing_url
            else ""
        )
        rows += f"""
        <tr>
            <td>{i}</td>
            <td>{html.escape(listing.full_address)}</td>
            <td>{html.escape(listing.price_display)}</td>
            <td>{html.escape(listing.beds_baths_display)}</td>
            <td>{html.escape(listing.sqft_display)}</td>
            <td>{html.escape(listing.open_house_display)}</td>
            <td>{html.escape(listing.source)}</td>
            <td>{link}</td>
        </tr>"""

    page_html = _html_wrapper(
        f"Open Houses near {html.escape(location)}",
        f"""
        <h1>Open Houses near {html.escape(location)}</h1>
        <p class="meta">Found {len(listings)} open houses | Generated {datetime.now().strftime("%Y-%m-%d %I:%M %p")}</p>
        <table>
            <thead>
                <tr>
                    <th>#</th><th>Address</th><th>Price</th><th>Beds/Baths</th>
                    <th>SqFt</th><th>Open House</th><th>Source</th><th>Link</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>""",
    )

    with open(filepath, "w") as f:
        f.write(page_html)


def save_html_tour(
    schedule: list[dict], total_drive_minutes: float, filepath: str, config: dict
) -> None:
    """Save tour schedule to an HTML file."""
    search = config.get("search", {})
    location = search.get("location", "Unknown")

    addresses = [entry["listing"].full_address for entry in schedule]
    maps_url = _build_google_maps_url(addresses)

    rows = ""
    for entry in schedule:
        listing = entry["listing"]
        stop_num = entry["stop"]
        arrive_by = entry.get("arrive_by", "")
        drive_min = entry.get("drive_minutes", 0)
        drive_text = f"{int(drive_min)} min" if stop_num > 1 else "Start"

        link = (
            f'<a href="{html.escape(listing.listing_url)}" target="_blank">View Listing</a>'
            if listing.listing_url
            else ""
        )
        rows += f"""
        <tr>
            <td class="stop">{stop_num}</td>
            <td>{html.escape(arrive_by)}</td>
            <td>{html.escape(listing.open_house_display)}</td>
            <td>{html.escape(listing.full_address)}</td>
            <td>{html.escape(listing.price_display)}</td>
            <td>{html.escape(listing.beds_baths_display)} | {html.escape(listing.sqft_display)}</td>
            <td>{drive_text}</td>
            <td>{link}</td>
        </tr>"""

    page_html = _html_wrapper(
        f"Open House Tour - {html.escape(location)}",
        f"""
        <h1>Open House Tour</h1>
        <p class="meta">{len(schedule)} stops | ~{int(total_drive_minutes)} min total driving |
            Generated {datetime.now().strftime("%Y-%m-%d %I:%M %p")}</p>
        <p><a href="{html.escape(maps_url)}" target="_blank" class="maps-link">
            Open Route in Google Maps</a></p>
        <table>
            <thead>
                <tr>
                    <th>Stop</th><th>Arrive By</th><th>Open House Window</th>
                    <th>Address</th><th>Price</th><th>Details</th>
                    <th>Drive</th><th>Link</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>""",
    )

    with open(filepath, "w") as f:
        f.write(page_html)


def _html_wrapper(title: str, body: str) -> str:
    """Wrap body content in a styled HTML page."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #1a1a2e; color: #e0e0e0; padding: 2rem;
        }}
        h1 {{ color: #00d4ff; margin-bottom: 0.5rem; }}
        .meta {{ color: #888; margin-bottom: 1.5rem; }}
        .maps-link {{
            display: inline-block; background: #00d4ff; color: #1a1a2e;
            padding: 0.6rem 1.2rem; border-radius: 6px; text-decoration: none;
            font-weight: 600; margin-bottom: 1.5rem;
        }}
        .maps-link:hover {{ background: #00b8d9; }}
        table {{
            width: 100%; border-collapse: collapse; background: #16213e;
            border-radius: 8px; overflow: hidden;
        }}
        th {{
            background: #0f3460; padding: 0.8rem; text-align: left;
            color: #00d4ff; font-size: 0.85rem; text-transform: uppercase;
        }}
        td {{ padding: 0.7rem 0.8rem; border-bottom: 1px solid #1a1a3e; }}
        tr:hover {{ background: #1a2744; }}
        .stop {{ font-size: 1.2rem; font-weight: bold; color: #00d4ff; text-align: center; }}
        a {{ color: #00d4ff; text-decoration: none; }}
        a:hover {{ text-decoration: underline; }}
    </style>
</head>
<body>
    {body}
</body>
</html>"""
