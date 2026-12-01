# Smallcase real-return tracker

`python build.py` rebuilds `index.html` from `data/trades.json`, `data/costs.json` and Yahoo Finance prices.
A weekday GitHub Actions job refreshes prices. After a rebalance, new fee or dividend, add it to the data files.
