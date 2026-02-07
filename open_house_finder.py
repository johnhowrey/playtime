#!/usr/bin/env python3
"""Open House Finder - Find and plan tours of open houses in your area.

Searches Redfin, Realtor.com, and Zillow for open houses matching your
criteria, then builds an optimized driving tour so you can see them all
efficiently.

Usage:
    python open_house_finder.py                  # Search + plan tour
    python open_house_finder.py --list-only      # Just list open houses
    python open_house_finder.py --config my.yaml # Use custom config file
    python open_house_finder.py --sources redfin,zillow  # Pick sources
    python open_house_finder.py --verbose        # Show debug output
"""

import argparse
import logging
import sys
from pathlib import Path

import yaml
from rich.console import Console
from rich.logging import RichHandler

from finder.display import display_results, display_tour_schedule
from finder.models import OpenHouse
from finder.router import plan_tour
from finder.sources.realtor import RealtorSource
from finder.sources.redfin import RedfinSource
from finder.sources.zillow import ZillowSource

console = Console()

SOURCES = {
    "redfin": RedfinSource,
    "realtor": RealtorSource,
    "zillow": ZillowSource,
}


def load_config(config_path: str) -> dict:
    """Load and validate the YAML config file."""
    path = Path(config_path)
    if not path.exists():
        console.print(f"[red]Config file not found: {config_path}[/red]")
        console.print("Run with --init to create a default config.yaml")
        sys.exit(1)

    with open(path) as f:
        config = yaml.safe_load(f)

    if not config or "search" not in config:
        console.print("[red]Invalid config file. Must contain a 'search' section.[/red]")
        sys.exit(1)

    return config


def create_default_config(path: str) -> None:
    """Create a default config.yaml file."""
    default = """# Open House Finder Configuration
# Edit these values to match your search criteria

search:
  # Location: city and state, or zip code
  location: "Austin, TX"

  # Price range (in dollars, use 0 for no limit)
  min_price: 300000
  max_price: 600000

  # Minimum number of bedrooms (0 for any)
  min_beds: 3

  # Minimum number of bathrooms (0 for any)
  min_baths: 2

  # Property types to include: house, condo, townhouse, multi_family
  # Leave empty for all types
  property_types:
    - house
    - townhouse

  # Minimum square footage (0 for any)
  min_sqft: 1500

  # Maximum square footage (0 for no limit)
  max_sqft: 0

  # How many days ahead to look for open houses (1-14)
  days_ahead: 7

output:
  # Sort results by: price, date, sqft, beds
  sort_by: date

  # Sort order: asc or desc
  sort_order: asc

  # Also save results to an HTML file (true/false)
  save_html: true

  # HTML output file path
  html_file: "open_houses.html"
"""
    with open(path, "w") as f:
        f.write(default)
    console.print(f"[green]Created default config at: {path}[/green]")
    console.print("Edit the file with your search criteria, then run again.")


def deduplicate(listings: list[OpenHouse]) -> list[OpenHouse]:
    """Remove duplicate listings found across multiple sources."""
    seen = {}
    unique = []

    for listing in listings:
        # Normalize address for comparison
        key = listing.address.lower().strip().replace(".", "").replace(",", "")
        if key not in seen:
            seen[key] = listing
            unique.append(listing)
        else:
            # Keep the one with more data
            existing = seen[key]
            if (listing.open_house_start and not existing.open_house_start) or (
                listing.sqft and not existing.sqft
            ):
                seen[key] = listing
                unique[unique.index(existing)] = listing

    return unique


def search_all_sources(
    config: dict, source_names: list[str] | None = None
) -> list[OpenHouse]:
    """Search all configured sources and merge results."""
    if source_names:
        active_sources = {
            k: v for k, v in SOURCES.items() if k in source_names
        }
    else:
        active_sources = SOURCES

    all_listings = []

    for name, source_cls in active_sources.items():
        console.print(f"[dim]Searching {name.title()}...[/dim]")
        try:
            source = source_cls()
            listings = source.search_open_houses(config)
            all_listings.extend(listings)
            console.print(
                f"  [green]Found {len(listings)} listings from {name.title()}[/green]"
            )
        except Exception as e:
            console.print(f"  [yellow]Warning: {name.title()} search failed: {e}[/yellow]")

    # Deduplicate across sources
    before = len(all_listings)
    all_listings = deduplicate(all_listings)
    dupes = before - len(all_listings)
    if dupes:
        console.print(f"[dim]Removed {dupes} duplicate listings[/dim]")

    return all_listings


def main():
    parser = argparse.ArgumentParser(
        description="Find open houses and plan an efficient tour",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--config", "-c", default="config.yaml", help="Path to config file (default: config.yaml)"
    )
    parser.add_argument(
        "--init", action="store_true", help="Create a default config.yaml and exit"
    )
    parser.add_argument(
        "--list-only", "-l", action="store_true", help="Just list open houses, skip tour planning"
    )
    parser.add_argument(
        "--sources",
        "-s",
        help="Comma-separated list of sources: redfin,realtor,zillow (default: all)",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Show debug output"
    )

    args = parser.parse_args()

    # Set up logging
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(message)s",
        handlers=[RichHandler(console=console, show_time=False, show_path=False)],
    )
    # Quiet down noisy libraries
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("requests").setLevel(logging.WARNING)

    if args.init:
        create_default_config(args.config)
        return

    # Load config
    config = load_config(args.config)
    search = config.get("search", {})

    # Print search summary
    console.print()
    console.print("[bold cyan]Open House Finder[/bold cyan]")
    console.print(f"[dim]Location:[/dim] {search.get('location', 'Not set')}")
    price_range = ""
    if search.get("min_price"):
        price_range += f"${search['min_price']:,}"
    else:
        price_range += "Any"
    price_range += " - "
    if search.get("max_price"):
        price_range += f"${search['max_price']:,}"
    else:
        price_range += "Any"
    console.print(f"[dim]Price:[/dim]    {price_range}")
    console.print(
        f"[dim]Beds:[/dim]     {search.get('min_beds', 'Any')}+ | "
        f"[dim]Baths:[/dim] {search.get('min_baths', 'Any')}+"
    )
    console.print()

    # Parse source selection
    source_names = None
    if args.sources:
        source_names = [s.strip().lower() for s in args.sources.split(",")]
        invalid = [s for s in source_names if s not in SOURCES]
        if invalid:
            console.print(
                f"[red]Unknown sources: {', '.join(invalid)}. "
                f"Valid: {', '.join(SOURCES.keys())}[/red]"
            )
            sys.exit(1)

    # Search
    listings = search_all_sources(config, source_names)

    if not listings:
        console.print("\n[yellow]No open houses found. Try adjusting your criteria.[/yellow]")
        return

    # Display results
    display_results(listings, config)

    # Plan tour
    if not args.list_only:
        console.print("[bold cyan]Planning your tour...[/bold cyan]")
        console.print(
            "[dim]Geocoding addresses and computing drive times "
            "(this uses free services, may be slow)...[/dim]"
        )
        schedule, total_drive = plan_tour(listings, config)
        display_tour_schedule(schedule, total_drive, config)


if __name__ == "__main__":
    main()
