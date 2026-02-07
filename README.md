# Open House Finder

Find open houses in your area from Redfin, Realtor.com, and Zillow -- then get an optimized driving tour so you can see them all without wasting time mapping it out yourself.

## What It Does

1. **Searches** Redfin, Realtor.com, and Zillow for open houses matching your criteria (location, price, beds, baths, sqft, property type)
2. **Deduplicates** listings found across multiple sites
3. **Displays** a clean, sorted list of all open houses
4. **Plans a driving tour** that orders the homes by location and open house time windows, minimizing your total drive time
5. **Generates a Google Maps link** for turn-by-turn directions of your optimized route
6. **Saves an HTML report** you can open in your browser

## Setup

```bash
pip install -r requirements.txt
```

## Configuration

Edit `config.yaml` with your search criteria:

```yaml
search:
  location: "Austin, TX"
  min_price: 300000
  max_price: 600000
  min_beds: 3
  min_baths: 2
  property_types:
    - house
    - townhouse
  min_sqft: 1500
  days_ahead: 7

output:
  sort_by: date       # price, date, sqft, beds
  sort_order: asc
  save_html: true
  html_file: "open_houses.html"
```

Or create a fresh config:
```bash
python open_house_finder.py --init
```

## Usage

```bash
# Search all sources + plan tour
python open_house_finder.py

# Just list open houses (no tour planning)
python open_house_finder.py --list-only

# Search specific sources only
python open_house_finder.py --sources redfin,zillow

# Use a different config file
python open_house_finder.py --config my_search.yaml

# Debug output
python open_house_finder.py --verbose
```

## How the Tour Planner Works

1. Geocodes all found addresses using OpenStreetMap/Nominatim (free)
2. Gets drive times between all pairs using OSRM (free)
3. For 10 or fewer homes: finds the mathematically optimal route considering open house time windows
4. For more homes: uses a time-window-aware nearest-neighbor algorithm
5. Outputs a stop-by-stop schedule with arrival times and a single Google Maps link

## Data Sources

- **Redfin** - Searches Redfin's publicly accessible API endpoints
- **Realtor.com** - Parses Realtor.com search results
- **Zillow** - Parses Zillow open house search results

Note: Web scraping can be fragile. If a source fails, the app continues with the others. Run with `--verbose` to see details.

## Tests

```bash
pip install pytest
pytest tests/ -v
```
