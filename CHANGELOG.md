# Changelog

## 1.0.1
- Fixed `PYTHONPATH=/app/src` in `Dockerfile` and `sys.path` in `main.py` so `freelancer_ma` imports cleanly in the ISLI container.

## 1.0.0
- Initial ISLI v2.0 Universal Skill Runtime release for `freelancer-ma-manager`.
- Added mission search with category, keyword, city, work mode, skill, and pagination filters.
- Added mission detail parser (Schema.org `JobPosting` JSON-LD + HTML + Livewire `missions.show` bids).
- Added `/connexion` authentication, cookie/CSRF session management, and Livewire 3 update client.
- Added authenticated actions: `submit_offer`, `toggle_favorite_mission`, `reveal_bid_price`, `get_account_dashboard`, `switch_currency`, and `publish_mission`.
