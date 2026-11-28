# Winter illness early warning

A dashboard that uses UK Google search interest for flu, colds and stomach bugs (norovirus) to show when winter illness is rising, so a hospital trust can book and start enhanced cleaning before wards have to close bays.

It is checked against official UKHSA figures for England: flu hospital admissions, flu test positivity and norovirus laboratory reports.

## How it stays up to date

A GitHub Action (`.github/workflows/update.yml`) runs every Monday and Friday at 07:00 UTC. It:

1. Downloads the latest five years of weekly Google Trends data (UK) and the latest UKHSA figures (`scripts/fetch_data.py`).
2. Commits any new data in `data/`.
3. Republishes the page on GitHub Pages.

If one source fails (Google sometimes blocks automated requests), the previous data is kept and `data/updated.json` records the failure. The page shows when each source last updated and warns if one is more than 10 days old.

To run an update straight away: **Actions → Update data and publish dashboard → Run workflow**.

## Signals and triggers

Each search term is divided by its usual summer level (the June to August median), then the terms are averaged into two signals:

- **Flu and colds**: flu, flu symptoms, cold symptoms, sore throat, cough. Amber at 2.5×, red at 3.5×.
- **Stomach bug**: norovirus, sickness bug. Amber at 2.0×, red at 3.0×.

Official flu figures can be viewed for England or any of the nine UKHSA regions (picked at the top of the page). Google does not publish weekly UK search data below nation level, so the search signal is UK-wide.

The triggers are set in `index.html` (`window.EW`) and are meant for November to March. They are a starting point to agree with the infection prevention and control team.

No patient or trust data is used.
