# Data sources: what we checked

Checked 2026-12-24 against live docs and live calls (test country: FR).
"Works" means a real call returned the expected data. Steam calls marked "Yes" were tested with a
real key sent in a header.

## CheapShark: other stores and all-time lows

Docs: https://apidocs.cheapshark.com/

| Need | Call | Key? | Result |
|---|---|---|---|
| Steam app ID to CheapShark ID | `/games?steamAppID=` | No | Works |
| Prices per store and cheapest price ever, with date | `/games?ids=`, up to 25 games | No | Works |
| Stores | `/stores` | No | Works, 13 active |
| Does it activate on Steam? | `/deals?id=`, field `steamworks` | No | Works. A best guess, asked once a month per game |
| Store link | `/redirect?dealID=` | No | Blocked by a security filter from the development machine, also in a real browser. **To be tried from a home connection** |

- **US dollars only.** Another currency would need another source.
- **Condition for free use:** people must be sent to stores through CheapShark's own links.
- **No big catalogues.** Its docs ask that the API not be used to collect a large cached catalogue,
  and warn of permanent blocks. Magpie only asks about watched games and shown picks.
- An unknown game gives a 404 with an empty list. That is an answer, not a fault.
- Too many requests gives a 429 with `Retry-After`. No exact limit is published.
- A descriptive User-Agent is required. It suggests adding a contact email; Magpie sends none.
- Gives no sale end date, voucher code, or full price history, and only a "best guess" about whether a
  deal activates on Steam. Sale end dates come from Steam, for Steam's own deals.

## Steam Web API (official)

Docs: https://partner.steamgames.com/doc/webapi_overview

| Need | Endpoint | Key? | Result |
|---|---|---|---|
| Library and playtime | `IPlayerService/GetOwnedGames` | Yes | Works with a real library |
| Recently played | `IPlayerService/GetRecentlyPlayedGames` | Yes | Works |
| Profile visibility | `ISteamUser/GetPlayerSummaries` | Yes | Works |
| Custom profile name to Steam ID | `ISteamUser/ResolveVanityURL` | Yes | Works |
| Wishlist | `IWishlistService/GetWishlist` | Yes | Works. **Without a key it silently answers with an empty list** |
| Reviews | `IUserReviewsService/GetAppReviews` | No | Works |
| All store apps | `IStoreService/GetAppList` | Yes | Works |

- The key can go in the `x-webapi-key` header.
- Seen live: an account whose profile is public (`communityvisibilitystate` 3) still returned an
  empty library with HTTP 200. A public profile does not prove that game details are readable.
- The library is returned only if game details are visible to us. An empty reply is therefore
  "unknown", never "owns nothing". The same goes for the wishlist.
- `IWishlistService` is in Steam's live API list; we found no Valve documentation page for it.
- Terms limit use to 100,000 calls a day (from a web search summary; the terms page itself
  was not reachable from the development environment).
- The old `store.steampowered.com/appreviews/` endpoint is deprecated and now redirects to the
  store home page. Do not use it.

## Steam store data (unofficial)

No official docs or stated limits. Isolate, cache heavily, expect breakage.

| Need | Endpoint | Key? | Result |
|---|---|---|---|
| Weighted tags, reviews, release, Deck/Linux support, player modes, controller | `IStoreBrowseService/GetItems` (batched) | No | Works |
| Steam price, regular price, discount end date | same call, `include_all_purchase_options` | No | Works |
| Find candidate games by tag | `IStoreQueryService/Query` | No | Works |
| Release date | same call, `coming_soon_display` says how exact it is | No | Works. "2027" arrives as 31 December 2027 |
| Tag names | `IStoreService/GetTagList` | No | Works |
| Genres, type, DLC list, adult content flags | `store.steampowered.com/api/appdetails` | No | Works |
| Search by title | `store.steampowered.com/api/storesearch` | No | Works; soundtracks are mixed in as `app` |

- Community reports put `appdetails` at about 200 requests per 5 minutes. Unconfirmed.
- Steam gives its own current price and a "lowest recent price", not an all-time low.

## Alerts

Discord and ntfy were not reachable from the development environment and have not been tested.

## Alert services (checked 2026-12-24)

| Service | How | Tested |
|---|---|---|
| ntfy | JSON to the server's root address; 4,096 bytes per message, 250 a day on ntfy.sh | Real alerts sent and read back |
| Discord webhook | `POST` with `wait=true`, one embed, mentions switched off; obeys `Retry-After` | Only against saved replies: needs the owner's webhook |

Steam's `IStoreQueryService/Query` (unofficial) returns up to 1,000 games with tags per call. Magpie asks for 250
at a time, best reviewed first (sort 21, found by testing), and gathers about 11,000 games a week. It supplies the
ordinary games your taste is compared with: 8 calls a month.
