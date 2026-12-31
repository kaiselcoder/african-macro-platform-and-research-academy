# african-macro-platform-and-research-academy
name: Update calendar
on:
  schedule:
    - cron: "0 */3 * * *"
  workflow_dispatch:
permissions:
  contents: write
jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install requests pypdf
      - run: python update.py
      - run: |
          git config user.name "calendar-bot"
          git config user.email "bot@users.noreply.github.com"
          git commit -am "Update data" || echo "No change"
          git push
